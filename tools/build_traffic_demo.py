"""Build a 12 second Standard traffic shot on a compact city grid. Run with hython."""
from pathlib import Path
import hou

root = Path(__file__).resolve().parents[1]
scene = root / "demos" / "metropolaris_traffic.hip"
if scene.exists():
    raise SystemExit("Scene already exists. Choose the next version.")
hou.hipFile.clear(suppress_save_prompt=True)
hou.hipFile.setName(str(scene))
if hou.nodeType(hou.lopNodeTypeCategory(), "metropolaris::city::1.40") is None:
    hou.hda.installFile("$HIP/../otls/metropolaris_city_1.40.hda", change_oplibraries_file=False)
node = hou.node("/stage").createNode("metropolaris::city::1.40", "Metropolaris")
node.setParms({"plan_source":"grid", "street_pattern":"grid", "grid_sizex":420, "grid_sizey":420,
               "grid_blockx":100, "grid_blocky":100, "lay_vehicles":1, "lay_utilities":1,
               "dens_vehicles":1.2, "traffic_mode":"standard", "traffic_speed":32, "traffic_phase":6,
               "traffic_end":288, "s_traffic":1, "s_plan":0, "look":"day"})
node.setDisplayFlag(True)
hou.setFps(24)
hou.playbar.setFrameRange(1,288)
hou.playbar.setPlaybackRange(1,288)
hou.setFrame(1)
stage = node.stage()
assert stage and not node.errors(), node.errors()
city = stage.GetPrimAtPath("/World/City")
info = city.GetCustomDataByKey("metropolaris:traffic")
assert info and info["drivers"] > 0 and stage.GetPrimAtPath("/World/City/Traffic/Lamps")
print("Traffic shot", info)
hou.hipFile.save(str(scene))
print("Saved", scene)
