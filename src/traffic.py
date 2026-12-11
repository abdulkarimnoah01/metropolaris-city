"""Shot-local lane traffic for the Metropolaris city. Embedded in the HDA PythonModule."""
import bisect
import collections
import hashlib
import json
import math
import os
import random
import re
import tempfile

import numpy as np
from pxr import Gf, Sdf, Usd, UsdGeom, UsdShade, Vt


def _road_key(point):
    return tuple(round(v, 2) for v in point)


class TrafficLane:
    def __init__(self, points, end, road, direction, number):
        self.points = points
        self.end = end
        self.road = road
        self.direction = direction
        self.number = number
        self.dist = [0.]
        for a, b in zip(points, points[1:]):
            self.dist.append(self.dist[-1] + math.dist(a, b))
        self.length = self.dist[-1]
        self.next = []
        self.signal = None
        self.crossing = False
        self.stop_margin = .1

    def pose(self, distance):
        i = min(len(self.points) - 2, max(0, bisect.bisect_right(self.dist, distance) - 1))
        a, b = self.points[i:i+2]
        u = min(1., max(0., (distance - self.dist[i]) / max(.0001, self.dist[i+1] - self.dist[i])))
        return tuple(x + u*(y-x) for x, y in zip(a, b)), math.atan2(a[2]-b[2], b[0]-a[0])

    def project(self, pos):
        best = (float("inf"), 0.)
        for i, (a, b) in enumerate(zip(self.points, self.points[1:])):
            v = tuple(y-x for x, y in zip(a, b))
            length = self.dist[i+1] - self.dist[i]
            u = min(1., max(0., sum((p-x)*d for p, x, d in zip(pos, a, v)) / max(.00001, length**2)))
            error = sum((p-x-u*d)**2 for p, x, d in zip(pos, a, v))
            best = min(best, (error, self.dist[i] + u*length))
        return best


def traffic_graph(roads, sidewalk=3.):
    """Split polylines at shared XYZ vertices, then connect matching directional lanes."""
    vertices = collections.Counter()
    for _, _, _, pts in roads:
        vertices.update(set(map(_road_key, pts)))
    starts = collections.defaultdict(list)
    by_road = collections.defaultdict(list)
    lanes = []
    widths = {road: width for road, width, _, _ in roads}
    for road, width, layout, pts in roads:
        back, forward, pitch, split, parking = layout
        cuts = [i for i, p in enumerate(pts) if i in (0, len(pts)-1) or vertices[_road_key(p)] > 1]
        for first, last in zip(cuts, cuts[1:]):
            for direction, lane_count in ((1, forward), (-1, back)):
                path = pts[first:last+1][::direction]
                start, end = _road_key(path[0]), _road_key(path[-1])
                # Inset both lane ends to leave room for a tangent-continuous junction curve.
                for number in range(lane_count):
                    offset = direction * split + pitch * (number + .5)
                    points = []
                    for i, (x, y, z) in enumerate(path):
                        a, b = path[max(0, i-1)], path[min(len(path)-1, i+1)]
                        length = math.hypot(b[0]-a[0], b[2]-a[2])
                        if length < .001:
                            continue
                        dx, dz = (b[0]-a[0])/length, (b[2]-a[2])/length
                        inset = min(width*.55, length*.23) if i in (0, len(path)-1) else 0.
                        if i == len(path)-1:
                            inset = -inset
                        points.append((x-dz*offset+dx*inset, y+.06+min(.02, width*.0005)+(b[1]-a[1])*inset/length, z+dx*offset+dz*inset))
                    if len(points)<2:
                        continue
                    lane = TrafficLane(points, end, road, direction, number)
                    starts[start].append(lane)
                    lanes.append(lane)
                    by_road[road, direction, number].append(lane)
    for lane in lanes:
        outgoing = starts[lane.end]
        groups = collections.defaultdict(list)
        for target in outgoing:
            groups[target.road, target.direction, target.end].append(target)
        options = [min(group, key=lambda t:abs(t.number-lane.number)) for group in groups.values()]
        # Opposite direction of the same road is a U-turn, allowed only at a dead end.
        lane.next = [t for t in options if (t.road, t.direction)!=(lane.road, -lane.direction)] or options
        if len(groups)>=3:
            lane.crossing = True
            _, yaw = lane.pose(lane.length)
            lane.signal = int(abs(math.sin(yaw)) > abs(math.cos(yaw)))
            # Keep the front bumper behind the painted bar and the crossing.
            curb = max(widths[t.road] for t in options) / 2
            end = lane.points[-1]
            inset = abs((end[0] - lane.end[0]) * math.cos(yaw) - (end[2] - lane.end[2]) * math.sin(yaw))
            lane.stop_margin = min(lane.length * .4, max(.1, curb + sidewalk + 3.5 - inset))
    return by_road


def _traffic_turn(source, target):
    a, yaw = source.pose(source.length)
    b, end_yaw = target.pose(0)
    arm = max(1., math.dist(a, b)*.5)
    p = (a[0]+arm*math.cos(yaw), a[1], a[2]-arm*math.sin(yaw))
    q = (b[0]-arm*math.cos(end_yaw), b[1], b[2]+arm*math.sin(end_yaw))
    points = []
    for i in range(13):
        u = i/12
        v = 1-u
        points.append(tuple(v**3*x+3*v*v*u*y+3*v*u*u*z+u**3*w for x, y, z, w in zip(a, p, q, b)))
    curve = TrafficLane(points, source.end, source.road, source.direction, source.number)
    curve.next = [target]
    return curve


def traffic_light(group, seconds, phase):
    """0 red, 1 amber, 2 green. One second of all-red at each handover."""
    t = (seconds + group*phase) % (2*phase)
    return 2 if t < phase-3 else 1 if t < phase-1 else 0


class TrafficDriver:
    def __init__(self, name, lane, distance, speed, seed):
        self.name, self.lane, self.s = name, lane, distance
        self.rng = random.Random("%s:traffic:%s" % (seed, name))
        self.cruise = speed*self.rng.uniform(.85, 1.0)
        self.speed = self.cruise
        self.target = None
        self.turning = False


def traffic_step(drivers, dt, seconds, standard, phase, turns):
    queues = collections.defaultdict(list)
    busy = set()
    merging = set()
    for car in drivers:
        queues[car.lane].append(car)
        if car.turning:
            busy.add(car.lane.end)
            merging.add(car.lane.next[0])
    gaps = {}
    entrance = {}
    for queue in queues.values():
        queue.sort(key=lambda c:c.s)
        entrance[queue[0].lane] = queue[0].s
        for follower, leader in zip(queue, queue[1:]):
            gaps[follower] = max(0., leader.s-follower.s-6.5)
    for car in drivers:
        lane = car.lane
        if car.target is None and lane.next:
            car.target = car.rng.choice(lane.next)
        left = lane.length-car.s
        gap = gaps.get(car, float("inf")) if standard else float("inf")
        blocked = car.target is None
        if standard and not car.turning and car.target:
            red = lane.signal is not None and traffic_light(lane.signal, seconds, phase)!=2
            blocked = (red or car.target in merging or (lane.crossing and lane.end in busy)
                       or entrance.get(car.target, float("inf")) < 7)
        if blocked:
            gap = min(gap, max(0., left-lane.stop_margin))
        desired = min(car.cruise, math.sqrt(5.*gap), gap/1.1)
        car.speed = max(car.speed-4.*dt, min(car.speed+2.*dt, desired))
        step = min(gap, car.speed*dt)
        if step < car.speed*dt:
            car.speed = step/dt
        car.s += step
        if car.s >= lane.length and car.target:
            target = car.target
            if car.turning:
                car.lane = target
                entrance[target] = 0.
            else:
                key = (lane, target)
                if key not in turns:
                    turns[key] = _traffic_turn(lane, target)
                car.lane = turns[key]
                busy.add(lane.end)
                merging.add(target)
            car.s = min(car.lane.length, car.s-lane.length)
            car.turning = not car.turning
            car.target = None

def _traffic_heads(stage, root, signals):
    """All visible lamps share a single instancer and three colored prototypes."""
    path = root + "/Traffic/Lamps"
    pi = UsdGeom.PointInstancer.Define(stage, path)
    protos = []
    for name, color in (("Red", (1, .015, .005)), ("Amber", (1, .45, .005)), ("Green", (.01, .95, .08))):
        sphere = UsdGeom.Sphere.Define(stage, path+"/Prototypes/"+name)
        sphere.CreateRadiusAttr(.18)
        sphere.CreateDisplayColorAttr([color])
        material = UsdShade.Material.Define(stage, path+"/Looks/"+name)
        shader = UsdShade.Shader.Define(stage, str(material.GetPath())+"/Surface")
        shader.CreateIdAttr("UsdPreviewSurface")
        shader.CreateInput("emissiveColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*color))
        material.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), "surface")
        UsdShade.MaterialBindingAPI.Apply(sphere.GetPrim()).Bind(material)
        protos.append(sphere.GetPath())
    pi.CreatePrototypesRel().SetTargets(protos)
    pi.CreatePositionsAttr([p for p, _ in signals])
    return pi.CreateProtoIndicesAttr()


def traffic_pick_positions(node, frame):
    """Displayed positions for ray tests. Author edits against the stable scatter positions."""
    stage = node.stage()
    root = node.evalParm("city_root").rstrip("/")
    cache_key = (node.cookCount(), frame)
    cached = node.cachedUserData("traffic_pick")
    if cached and cached[0] == cache_key:
        return cached[1]
    positions = {}
    tiles = stage.GetPrimAtPath(root + "/Tiles")
    paths = [t.GetPath().AppendPath("Dressing/Vehicles") for t in tiles.GetChildren()] if tiles else []
    paths.append(root + "/Merged/Vehicles")
    xf = UsdGeom.XformCache(frame)
    for path in paths:
        prim = stage.GetPrimAtPath(path)
        if not prim or not prim.IsActive() or UsdGeom.Imageable(prim).ComputeVisibility(frame) == "invisible":
            continue
        pi = UsdGeom.PointInstancer(prim)
        hidden = set(pi.GetInvisibleIdsAttr().Get(frame) or ())
        matrix = xf.GetLocalToWorldTransform(prim)
        positions.update((name, tuple(matrix.Transform(Gf.Vec3d(point))))
                         for name, ident, point in zip(prim.GetAttribute("metropolaris:instanceIds").Get(),
                                                       pi.GetIdsAttr().Get(), pi.GetPositionsAttr().Get(frame))
                         if ident not in hidden)
    node.setCachedUserData("traffic_pick", (cache_key, positions))
    return positions


def cook_traffic(lop):
    import hou
    import loputils
    node = lop.parent()
    mode = node.parm("traffic_mode").evalAsString()
    if mode == "off":
        return
    start, end = (node.evalParm(k) for k in ("traffic_start", "traffic_end"))
    if end < start or end-start > 2400:
        raise hou.NodeError("Traffic shot range must span 0 to 2400 frames.")
    root = node.evalParm("city_root").rstrip("/")
    speed = max(.1, min(70., node.evalParm("traffic_speed")/3.6))
    phase = max(5., node.evalParm("traffic_phase"))
    seed = node.evalParm("traffic_seed")
    stride = max(1, min(12, node.evalParm("traffic_stride")))
    fps = hou.fps()
    stage = lop.editableStage()
    city = stage.GetPrimAtPath(root)
    if not city:
        return
    data = city.GetAttribute("metropolaris:trafficRoads").Get()
    if not data:
        return
    # Hash only lane and placement inputs. A lighting or building edit can reuse the shot.
    cache_dir = node.evalParm("traffic_cache").strip()
    sidewalk = node.evalParm("sidewalk")
    signature = hashlib.sha256(repr((4, root, mode, start, end, speed, phase, seed, stride, fps, sidewalk)).encode())
    signature.update(data.encode())
    sources = []
    tiles = city.GetChild("Tiles")
    merged = city.GetChild("Merged")
    parents = [t.GetChild("Dressing") for t in tiles.GetChildren()] if tiles else []
    parents.append(merged)
    xforms = UsdGeom.XformCache()
    for parent in parents:
        if not parent or not parent.IsActive():
            continue
        for kind in ("Vehicles", "Signals"):
            prim = parent.GetChild(kind)
            if not prim or not prim.IsActive() or not prim.IsA(UsdGeom.PointInstancer):
                continue
            if UsdGeom.Imageable(prim).ComputeVisibility() == "invisible":
                continue
            pi = UsdGeom.PointInstancer(prim)
            xf = xforms.GetLocalToWorldTransform(prim)
            names = list(prim.GetAttribute("metropolaris:instanceIds").Get() or ())
            signature.update(repr((str(prim.GetPath()), names, xf)).encode())
            for attr in (pi.GetPositionsAttr(), pi.GetOrientationsAttr(), pi.GetScalesAttr(),
                         pi.GetIdsAttr(), pi.GetInvisibleIdsAttr()):
                value = attr.Get()
                if value:
                    signature.update(np.asarray(value).tobytes())
            sources.append((prim, pi, kind, names, xf))
    key = signature.hexdigest()
    filename = os.path.join(cache_dir, "traffic_"+key+".usdc") if cache_dir else None
    if filename and os.path.isfile(filename):
        cached_layer = Sdf.Layer.FindOrOpen(filename)
        if cached_layer:
            lop.addSubLayer(cached_layer.identifier)
            return
    cached = node.cachedUserData("traffic_shot")
    if not filename and cached and cached[0] == key:
        lop.addSubLayer(cached[1].identifier)
        return
    graph = traffic_graph(json.loads(data), sidewalk)
    layer = loputils.createPythonLayer(lop)
    shot = Usd.Stage.Open(layer)
    batches, drivers, signals = [], [], []
    for prim, pi, kind, names, xf in sources:
        positions = pi.GetPositionsAttr().Get()
        rotations = pi.GetOrientationsAttr().Get()
        hidden = set(pi.GetInvisibleIdsAttr().Get() or ())
        ids = pi.GetIdsAttr().Get()
        inv = xf.GetInverse()
        entries = []
        for i, name in enumerate(names):
            if hidden and ids[i] in hidden:
                continue
            match = re.fullmatch(r"(.+)_\d+_v(-?1)_(\d+)_\d+", name) if kind=="Vehicles" else re.fullmatch(r"(.+)_\d+_sig(-?1)", name)
            if not match:
                continue
            rid, direction = match.group(1), int(match.group(2))
            lanes = graph.get((rid, direction, int(match.group(3)) if kind=="Vehicles" else 0))
            if not lanes:
                continue
            world = xf.Transform(Gf.Vec3d(positions[i]))
            if kind=="Signals":
                if mode=="standard":
                    lane = min(lanes, key=lambda l: math.dist(world, l.points[-1]))
                    if lane.signal is not None:
                        head = rotations[i].Transform(Gf.Vec3h(3.57, 5.4, .24))
                        signals.append((xf.Transform(Gf.Vec3d(positions[i])+Gf.Vec3d(head)), lane.signal))
                continue
            _, distance, lane = min(((*l.project(world), l) for l in lanes), key=lambda r:r[0])
            car = TrafficDriver(name, lane, distance, speed, seed)
            yaw = lane.pose(distance)[1]
            entries.append((i, car, yaw, rotations[i]))
            drivers.append(car)
        if entries:
            pad = Gf.Vec3f(10.*max((max(v) for v in pi.GetScalesAttr().Get()), default=1.))
            animated = UsdGeom.PointInstancer(shot.OverridePrim(prim.GetPath()))
            batches.append((animated, positions, rotations, inv, entries, pad))
    if not drivers:
        return
    lamps = _traffic_heads(shot, root, signals) if signals else None
    shot.OverridePrim(root).SetCustomDataByKey("metropolaris:traffic",
        dict(mode=mode, first=start, last=end, drivers=len(drivers), sampleEvery=stride))
    drivers.sort(key=lambda c:c.name)
    turns = {}
    tick = 0
    previous = {}
    for frame in list(range(start, end, stride))+[end]:
        seconds = (frame-start)/fps
        sample_tick = seconds * 12.
        target_tick = math.ceil(sample_tick - 1e-9)
        while tick < target_tick:
            if tick + 1 == target_tick:
                previous = {car: car.lane.pose(car.s) for car in drivers}
            traffic_step(drivers, 1./12, tick/12., mode == "standard", phase, turns)
            tick += 1
        if lamps:
            lamps.Set([traffic_light(group, seconds, phase) for _, group in signals], frame)
        for pi, positions, rotations, inv, entries, pad in batches:
            for i, car, initial, orient in entries:
                pos, yaw = car.lane.pose(car.s)
                rewind = tick - sample_tick
                if rewind > 1e-8:
                    last, heading = previous[car]
                    pos = tuple(b + rewind * (a-b) for a,b in zip(last,pos))
                    yaw += rewind * math.remainder(heading - yaw, 2*math.pi)
                positions[i] = Gf.Vec3f(inv.Transform(Gf.Vec3d(*pos)))
                half = (yaw-initial)*.5
                rotations[i] = Gf.Quath(math.cos(half), Gf.Vec3h(0, math.sin(half), 0))*orient
            pi.CreatePositionsAttr().Set(positions, frame)
            pi.CreateOrientationsAttr().Set(rotations, frame)
            # Keep bounds valid even when an initially tiled driver crosses the whole city.
            extent = UsdGeom.PointBased.ComputeExtent(positions)
            pi.CreateExtentAttr().Set([extent[0]-pad, extent[1]+pad], frame)
    if filename:
        os.makedirs(cache_dir, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=cache_dir, suffix=".usdc", delete=False) as temp:
            temp_path = temp.name
        try:
            if not layer.Export(temp_path):
                raise hou.NodeError("Could not write traffic shot cache.")
            if not os.path.exists(filename):
                os.replace(temp_path, filename)
        finally:
            if os.path.exists(temp_path):
                os.unlink(temp_path)
        lop.addSubLayer(filename)
    else:
        node.setCachedUserData("traffic_shot", (key, layer))
        lop.addSubLayer(layer.identifier)
