"""Importadores das bases estaduais (ver `state_layers/sources.py`).

Cada base junta várias camadas, de servidores estaduais diferentes, que caem
com frequência. Por isso a atualização é por camada: a que responder é
recarregada; a que falhar mantém no banco o que já tinha, e a falha vai para
o log. Só dá erro quando nenhuma camada responde."""
import logging

from django.core.cache import cache
from django.db import connection, models, transaction

from control_panel.layer_updates import record_layer_update
from kernel.service.bulk_shapefile_importer import SRID, BulkShapefileImporter
from kernel.utils import model_count_cache_key
from state_layers import sources
from state_layers.models import (
    StateConservationUnit,
    StateDeforestationAlert,
    StateEmbargo,
    StateSuppressionAuthorization,
)

logger = logging.getLogger(__name__)


class _StateLayerImporter(BulkShapefileImporter):
    archive_field = None

    def missing_archive_message(self):
        return "Esta base vem das APIs dos órgãos estaduais e não usa arquivo."

    def get_sources(self):
        raise NotImplementedError

    def _char_limits(self):
        return {
            f.name: f.max_length for f in self.model._meta.get_fields()
            if isinstance(f, models.CharField) and f.max_length
        }

    def _build(self, src, row, user, limits):
        fields = src.mapper(row)
        for name, value in fields.items():
            if isinstance(value, str) and name in limits:
                fields[name] = value[: limits[name]]
        wkt = row.geometry.wkt
        instance = self.model(
            **fields,
            uf=src.uf,
            agency=src.agency,
            geometry=wkt,
            created_by=user,
            source=src.label,
        )
        self._apply_geometry(instance, wkt)
        return instance

    def execute(self):
        user = self._get_user()
        configured = self.get_sources()
        loaded, failed = [], []
        for src in configured:
            try:
                df = src.fetch()
                if df.crs is not None and df.crs.to_epsg() != SRID:
                    df = df.to_crs(epsg=SRID)
                # Página repetida na paginação do servidor: mesma geometria e
                # mesmos campos não entram duas vezes.
                key = df.geometry.to_wkb(hex=True) + df.drop(columns=df.geometry.name).astype(str).agg("|".join, axis=1)
                df = df.loc[~key.duplicated()]
                loaded.append((src, df))
            except Exception as exc:  # rede, HTTP, JSON, camada renomeada
                logger.warning("Base estadual %s: falha em %s (%s): %s", self.model.__name__, src.label, src.layer or src.url, exc)
                failed.append(src.label)
        if not loaded:
            raise ValueError("Nenhum órgão estadual respondeu: " + "; ".join(failed))

        limits = self._char_limits()
        connection.close()  # o download pode levar minutos (ver BulkShapefileImporter)
        total = 0
        with transaction.atomic():
            qs = self.model.objects.all()
            # Recarrega só as camadas que responderam; tira as que saíram do catálogo.
            stale = qs.filter(source__in=[src.label for src, _ in loaded]) | qs.exclude(
                source__in=[src.label for src in configured]
            )
            stale._raw_delete(stale.db)
            for src, df in loaded:
                chunk = []
                for _, row in df.iterrows():
                    chunk.append(self._build(src, row, user, limits))
                    if len(chunk) >= self.batch_size:
                        self.model.objects.bulk_create(chunk, batch_size=self.batch_size)
                        total += len(chunk)
                        chunk = []
                if chunk:
                    self.model.objects.bulk_create(chunk, batch_size=self.batch_size)
                    total += len(chunk)

        cache.delete(model_count_cache_key(self.model))
        record_layer_update(self.model.__name__, self.model.objects.count())
        if failed:
            logger.warning("Base estadual %s: mantidos os dados antigos de %s", self.model.__name__, "; ".join(failed))
        return total


class StateEmbargoImporter(_StateLayerImporter):
    model = StateEmbargo

    def get_sources(self):
        return sources.EMBARGO_SOURCES


class StateSuppressionAuthorizationImporter(_StateLayerImporter):
    model = StateSuppressionAuthorization

    def get_sources(self):
        # O Painel Verde de SP abre uma camada por ano: a lista muda na virada do ano.
        return sources.suppression_sources()


class StateConservationUnitImporter(_StateLayerImporter):
    model = StateConservationUnit

    def get_sources(self):
        return sources.UC_SOURCES


class StateDeforestationAlertImporter(_StateLayerImporter):
    model = StateDeforestationAlert

    def get_sources(self):
        return sources.ALERT_SOURCES
