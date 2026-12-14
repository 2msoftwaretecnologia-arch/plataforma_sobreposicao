from analysis.services.analyze_coordinates.overlap.overlap_service import OverlapService
from car_system.models import SicarRecord
from analysis.services.analyze_coordinates.overlap import live_layers
from car_system.services import sicar_wfs


class OverlapPipeline:
    """
    Pipeline responsible for orchestrating overlap computation
    and applying formatters to each environmental layer.
    """

    def run(self, target, layers, formatters, progress=None):
        """`progress` (opcional, ver `analysis_progress.AnalysisProgress`) é
        avisado antes e depois de cada camada — e pode interromper a análise
        se o usuário cancelou."""
        service = OverlapService(target)
        result = {}

        for layer in layers:
            layer_name = layer.__name__

            formatter = formatters.get(layer)
            if formatter is None:
                raise ValueError(f"No formatter registered for layer: {layer_name}")

            if progress:
                progress.layer_started(layer)
            if layer is SicarRecord:
                # Traz do WFS do SICAR os imóveis atuais da área antes de
                # cruzar; se falhar, cruza com o que já está no banco.
                target.sicar_warning = sicar_wfs.sync_geometry(target.geometry).warning
            elif layer in live_layers.LIVE_LAYERS:
                # Fora do TO, PRODES e MapBiomas vêm da API só no retângulo da
                # área (ver `live_layers`); se falhar, cruza com o banco.
                warning = live_layers.sync_geometry(layer, target.geometry)
                if warning:
                    target.live_warnings = [*getattr(target, "live_warnings", []), warning]
            rows = service.compute_intersections(layer)
            if progress:
                progress.layer_done(layer, rows)

            # O objeto já vem carregado em `row["instance"]` (calculado durante
            # a intersecção no banco) — evita um SELECT extra por resultado.
            result[layer_name] = [
                formatter.format(row["instance"], row) for row in rows
            ]

        return result
