STAGES = ("synthesis", "floorplan", "placement", "cts", "routing", "final")

PARAMETER_INVALIDATION = {
    "CLOCK_PERIOD": "synthesis", "CORE_UTILIZATION": "floorplan",
    "CORE_ASPECT_RATIO": "floorplan", "CORE_MARGIN": "floorplan",
    "PLACE_DENSITY": "placement", "PLACE_DENSITY_LB_ADDON": "placement",
    "GPL_TIMING_DRIVEN": "placement",
    "GPL_ROUTABILITY_DRIVEN": "placement", "CELL_PAD_IN_SITES_GLOBAL_PLACEMENT": "placement",
    "SETUP_SLACK_MARGIN": "placement", "HOLD_SLACK_MARGIN": "placement",
    "GRT_ADJUSTMENT": "routing",
}

def earliest_invalidated_stage(parameters: dict[str, object]) -> str:
    indices = [STAGES.index(PARAMETER_INVALIDATION[p]) for p in parameters if p in PARAMETER_INVALIDATION]
    return STAGES[min(indices)] if indices else "synthesis"
