import os
import sys
from pathlib import Path

home = Path(os.environ.get("ENERGYPLUS_HOME", r"C:\EnergyPlusV26-1-0"))
if not (home / "pyenergyplus").exists():
    raise RuntimeError("ENERGYPLUS_HOME is not set correctly or pyenergyplus is unavailable")

sys.path.insert(0, str(home))
from pyenergyplus.api import EnergyPlusAPI
api = EnergyPlusAPI()
state = api.state_manager.new_state()

found = []

def callback(s):
    if not api.exchange.api_data_fully_ready(s):
        return
    print("ENERGYP+ API ready")
    try:
        zones = api.exchange.get_object_names(s, "Zone")
        print("zones:", zones[:20])
    except Exception as e:
        print("zone names error", e)
    try:
        csv = api.exchange.list_available_api_data_csv(s).decode("utf-8", errors="ignore")
    except Exception as e:
        print("csv error", e)
        return
    for term in [
        "Zone Mean Air Temperature",
        "Zone Thermal Comfort Fanger Model PMV",
        "Zone People Occupant Count",
        "Electricity:Facility",
        "Electricity Facility",
        "ElectricityFacility",
    ]:
        print(f"--- matches for {term} ---")
        for line in csv.splitlines():
            if term in line:
                print(line)
    print("--- filtered PMV/Electricity/temperature lines ---")
    for line in csv.splitlines():
        if any(x in line for x in ["PMV", "Electricity", "Zone Mean Air Temperature", "Zone People Occupant Count"]):
            print(line)
    sys.exit(0)

api.runtime.callback_end_zone_timestep_after_zone_reporting(state, callback)
print("starting discovery run")
result = api.runtime.run_energyplus(
    state,
    [
        "-w",
        "weather/USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.epw",
        "-d",
        "outputs/energyplus/discovery",
        "models/medium_office_agent.idf",
    ],
)
print("run result", result)
api.state_manager.delete_state(state)
