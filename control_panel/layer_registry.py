"""
Registro operacional das camadas de SHP: liga cada 'modelo' (mesma chave usada
em `bases_config.BASES_CONFIG`) à classe do Model e à classe Importer usada
para (re)processar o arquivo enviado.

Usado pelas views de upload/processar/excluir do painel "Bases de Dados",
para não repetir em cada view qual Importer/Model pertence a qual camada.
"""

from car_system.models import (
    SicarRecord,
    DeclaredHydrography,
    CarEstadual2023,
    DeclaredApp,
    DeclaredNativeVegetation,
    DeclaredLegalReserve,
    DeclaredConsolidatedArea,
    DeclaredRestrictedUse,
    DeclaredFallowArea,
    DeclaredAdministrativeEasement,
)
from car_system.tasks.sicar_importer import SicarImporter
from car_system.tasks.hydrography_importer import HydrographyImporter
from car_system.tasks.car_estadual_2023_importer import CarEstadual2023Importer
from car_system.tasks.declared_theme_importer import (
    DeclaredAppImporter,
    DeclaredNativeVegetationImporter,
    DeclaredLegalReserveImporter,
    DeclaredConsolidatedAreaImporter,
    DeclaredRestrictedUseImporter,
    DeclaredFallowAreaImporter,
    DeclaredAdministrativeEasementImporter,
)

from environmental_layers.models import (
    ZoningArea,
    PhytoecologyArea,
    EnvironmentalProtectionArea,
    IndigenousArea,
)
from environmental_layers.tasks.zoning_importer import ZoningAreaImporter
from environmental_layers.tasks.phytoecology_importer import PhytoecologyAreaImporter
from environmental_layers.tasks.protection_area_importer import EnvironmentalProtectionAreaImporter
from environmental_layers.tasks.indigenous_area_importer import IndigenousAreaImporter

from naturatins.models import Quilombolas, Paths, ConservationUnits, MunicipalBoundaries
from naturatins.tasks.quilombolas_importer import QuilombolasImporter
from naturatins.tasks.paths_importer import PathsImporter
from naturatins.tasks.conservation_units_importer import ConservationUnitsImporter
from naturatins.tasks.municipal_boundaries_importer import MunicipalBoundariesImporter

from gov.models import Sigef, Ruralsettlement, SnicTotal
from gov.tasks.sigef_importer import SigefImporter
from gov.tasks.ruralsettlement_importer import RuralsettlementImporter
from gov.tasks.snic_total_importer import SnicTotalImporter

from deforestation_fires.models import DeforestationMapbiomas, Embargoes, Prodes
from deforestation_fires.tasks.deforestation_mapbiomas_importer import DeforestationMapbiomasImporter
from deforestation_fires.tasks.embargoe_importer import EmbargoesImporter
from deforestation_fires.tasks.prodes_importer import ProdesImporter
from deforestation_fires.models import (
    MptoAuthorizedDeforestation,
    MptoRealTimeAlert,
    MptoDeforestationClassification,
    MptoPropertyAlertHistory,
)
from deforestation_fires.tasks.mpto_importers import (
    MptoAuthorizedDeforestationImporter,
    MptoRealTimeAlertImporter,
    MptoDeforestationClassificationImporter,
    MptoPropertyAlertHistoryImporter,
)

from state_layers.models import (
    StateEmbargo,
    StateSuppressionAuthorization,
    StateConservationUnit,
    StateDeforestationAlert,
    IcmbioEmbargo,
    NationalConservationUnit,
    PublicForest,
    MiningProcess,
    Cave,
)
from state_layers.tasks.importers import (
    StateEmbargoImporter,
    StateSuppressionAuthorizationImporter,
    StateConservationUnitImporter,
    StateDeforestationAlertImporter,
    IcmbioEmbargoImporter,
    NationalConservationUnitImporter,
    PublicForestImporter,
    MiningProcessImporter,
    CaveImporter,
)

from seplan.models import Highways, Ipuca
from seplan.tasks.Highways_importer import HighwaysImporter
from seplan.tasks.ipuca_importer import IpucaImporter


LAYER_REGISTRY = {
    "ZoningArea": {"model": ZoningArea, "importer": ZoningAreaImporter},
    "PhytoecologyArea": {"model": PhytoecologyArea, "importer": PhytoecologyAreaImporter},
    "EnvironmentalProtectionArea": {"model": EnvironmentalProtectionArea, "importer": EnvironmentalProtectionAreaImporter},
    "IndigenousArea": {"model": IndigenousArea, "importer": IndigenousAreaImporter},
    "SicarRecord": {"model": SicarRecord, "importer": SicarImporter},
    "DeclaredHydrography": {"model": DeclaredHydrography, "importer": HydrographyImporter},
    "CarEstadual2023": {"model": CarEstadual2023, "importer": CarEstadual2023Importer},
    "DeclaredApp": {"model": DeclaredApp, "importer": DeclaredAppImporter},
    "DeclaredNativeVegetation": {"model": DeclaredNativeVegetation, "importer": DeclaredNativeVegetationImporter},
    "DeclaredLegalReserve": {"model": DeclaredLegalReserve, "importer": DeclaredLegalReserveImporter},
    "DeclaredConsolidatedArea": {"model": DeclaredConsolidatedArea, "importer": DeclaredConsolidatedAreaImporter},
    "DeclaredRestrictedUse": {"model": DeclaredRestrictedUse, "importer": DeclaredRestrictedUseImporter},
    "DeclaredFallowArea": {"model": DeclaredFallowArea, "importer": DeclaredFallowAreaImporter},
    "DeclaredAdministrativeEasement": {"model": DeclaredAdministrativeEasement, "importer": DeclaredAdministrativeEasementImporter},
    "Quilombolas": {"model": Quilombolas, "importer": QuilombolasImporter},
    "Paths": {"model": Paths, "importer": PathsImporter},
    "ConservationUnits": {"model": ConservationUnits, "importer": ConservationUnitsImporter},
    "MunicipalBoundaries": {"model": MunicipalBoundaries, "importer": MunicipalBoundariesImporter},
    "Sigef": {"model": Sigef, "importer": SigefImporter},
    "Ruralsettlement": {"model": Ruralsettlement, "importer": RuralsettlementImporter},
    "SnicTotal": {"model": SnicTotal, "importer": SnicTotalImporter},
    "DeforestationMapbiomas": {"model": DeforestationMapbiomas, "importer": DeforestationMapbiomasImporter},
    "Embargoes": {"model": Embargoes, "importer": EmbargoesImporter},
    "Prodes": {"model": Prodes, "importer": ProdesImporter},
    "MptoAuthorizedDeforestation": {"model": MptoAuthorizedDeforestation, "importer": MptoAuthorizedDeforestationImporter},
    "MptoRealTimeAlert": {"model": MptoRealTimeAlert, "importer": MptoRealTimeAlertImporter},
    "MptoDeforestationClassification": {"model": MptoDeforestationClassification, "importer": MptoDeforestationClassificationImporter},
    "MptoPropertyAlertHistory": {"model": MptoPropertyAlertHistory, "importer": MptoPropertyAlertHistoryImporter},
    "StateEmbargo": {"model": StateEmbargo, "importer": StateEmbargoImporter},
    "StateSuppressionAuthorization": {"model": StateSuppressionAuthorization, "importer": StateSuppressionAuthorizationImporter},
    "StateConservationUnit": {"model": StateConservationUnit, "importer": StateConservationUnitImporter},
    "StateDeforestationAlert": {"model": StateDeforestationAlert, "importer": StateDeforestationAlertImporter},
    "IcmbioEmbargo": {"model": IcmbioEmbargo, "importer": IcmbioEmbargoImporter},
    "NationalConservationUnit": {"model": NationalConservationUnit, "importer": NationalConservationUnitImporter},
    "PublicForest": {"model": PublicForest, "importer": PublicForestImporter},
    "MiningProcess": {"model": MiningProcess, "importer": MiningProcessImporter},
    "Cave": {"model": Cave, "importer": CaveImporter},
    "Highways": {"model": Highways, "importer": HighwaysImporter},
    "Ipuca": {"model": Ipuca, "importer": IpucaImporter},
}
