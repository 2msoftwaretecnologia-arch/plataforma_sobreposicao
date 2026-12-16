"""Importadores das bases estaduais (ver `state_layers/sources.py`).

Cada base junta várias camadas, de servidores estaduais diferentes, que caem
com frequência. Por isso a atualização é por camada: a que responder é
recarregada; a que falhar mantém no banco o que já tinha, e a falha vai para
o log. Só dá erro quando nenhuma camada responde.

As bases federais (`state_layers/national_sources.py`) usam o mesmo esquema;
os processos minerários seguem o PRODES: só o Tocantins é importado, o resto
vem ao vivo na análise (ver `live_layers`)."""
import logging

from django.core.cache import cache
from django.db import connection, models, transaction

from control_panel.layer_updates import record_layer_update
from kernel.service.bulk_shapefile_importer import SRID, BulkShapefileImporter
from kernel.utils import model_count_cache_key
from state_layers import national_sources, sources
from state_layers.models import (
    Cave,
    IcmbioEmbargo,
    MiningProcess,
    NationalConservationUnit,
    PublicForest,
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
        # UF e órgão vêm da camada, a não ser que o mapeador traga os da
        # própria feição (bases federais, que cobrem vários estados).
        model_fields = {f.name for f in self.model._meta.get_fields()}
        for name, default in (("uf", src.uf), ("agency", src.agency)):
            if name in model_fields and not fields.get(name):
                fields[name] = default
        for name, value in fields.items():
            if isinstance(value, str) and name in limits:
                fields[name] = value[: limits[name]]
        wkt = row.geometry.wkt
        instance = self.model(
            **fields,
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


class IcmbioEmbargoImporter(_StateLayerImporter):
    model = IcmbioEmbargo

    def missing_archive_message(self):
        return "Esta base vem da API da INDE e não usa arquivo."

    def get_sources(self):
        return national_sources.ICMBIO_EMBARGO_SOURCES


class NationalConservationUnitImporter(_StateLayerImporter):
    model = NationalConservationUnit

    def missing_archive_message(self):
        return "Esta base vem da API da INDE e não usa arquivo."

    def get_sources(self):
        return national_sources.CNUC_SOURCES


class PublicForestImporter(_StateLayerImporter):
    model = PublicForest

    def missing_archive_message(self):
        return "Esta base vem da API do Serviço Florestal Brasileiro e não usa arquivo."

    def get_sources(self):
        return national_sources.CNFP_SOURCES


class CaveImporter(_StateLayerImporter):
    model = Cave

    def missing_archive_message(self):
        return "Esta base vem da API da INDE e não usa arquivo."

    def get_sources(self):
        return national_sources.CAVE_SOURCES


class MiningProcessImporter(BulkShapefileImporter):
    """Processos minerários do Tocantins (SIGMINE/ANM). Fora do TO a análise
    consulta ao vivo só o retângulo da área (ver `live_layers`)."""
    model = MiningProcess
    source = "SIGMINE (ANM)"

    def missing_archive_message(self):
        return "Esta base vem da API do SIGMINE (ANM) e não usa arquivo."

    def load_dataframe(self):
        return national_sources.fetch_mining(where="UF='TO'")

    def natural_key(self, row):
        return row.get("processo")

    def format_fields(self, row):
        fields = national_sources.mining_fields(row)
        for f in self.model._meta.get_fields():
            if isinstance(f, models.CharField) and f.max_length and isinstance(fields.get(f.name), str):
                fields[f.name] = fields[f.name][: f.max_length]
        return fields
