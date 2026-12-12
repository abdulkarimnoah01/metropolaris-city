"""Metropolaris Solaris sidewalk replacement. Embedded in a downstream Python LOP."""
import hou
import base64
import zlib
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import numpy as np
from pxr import Gf, UsdGeom, UsdShade, Sdf, Vt


def paving(stage, path, module, plan):
    types = Sdf.ValueTypeNames
    looks = {}

    def material(name, color, metal=0., texture=False):
        base = path + '/Looks/' + name
        mat = UsdShade.Material.Define(stage,base)
        looks[name] = mat
        shader = UsdShade.Shader.Define(stage,base+'/Surface')
        shader.CreateIdAttr('ND_standard_surface_surfaceshader')
        shader.CreateInput('base',types.Float).Set(1.)
        shader.CreateInput('metalness',types.Float).Set(metal)
        shader.CreateInput('specular_roughness',types.Float).Set(.68)
        albedo = shader.CreateInput('base_color',types.Color3f)
        albedo.Set(Gf.Vec3f(*color))
        if texture:
            graph = module._MX(stage,base)
            uv = graph.n('ND_texcoord_vector2',types.Float2)
            # Vary the slab tone and scale of the procedural aggregate in metre UVs.
            tint = graph.n('ND_geompropvalue_float',types.Float,geomprop='shade')
            x,y = graph.split(uv,2)
            pos = graph.n('ND_combine3_vector3',types.Float3,in1=x,in2=y,in3=.32)
            grain = graph.n('ND_fractal3d_float',types.Float,position=pos,octaves=module._K(5,types.Int))
            value = graph.mul(tint,graph.add(.28,graph.mul(.12,grain)))
            rgb = graph.n('ND_multiply_color3FA',types.Color3f,in1=module._K(Gf.Vec3f(1.,.95,.88),types.Color3f),in2=value)
            albedo.ConnectToSource(rgb.sh.ConnectableAPI(),rgb.name)
        mat.CreateSurfaceOutput('mtlx').ConnectToSource(shader.ConnectableAPI(),'out')

    material('Stone',(.38,.35,.32),texture=True)
    material('Joint',(.055,.042,.034))
    material('Iron',(.105,.098,.091),.36)
    material('Steel',(.215,.207,.196),.55)
    material('Recess',(.014,.012,.01))

    def bind(prim, name):
        UsdShade.MaterialBindingAPI.Apply(prim).Bind(looks[name])

    points, counts, indices, uvs, shades = [], [], [], [], []

    def face(vertices,brightness,offset):
        indices.extend(range(len(points),len(points)+len(vertices)))
        counts.append(len(vertices))
        points.extend(vertices)
        shades.append(brightness)
        vertical = max(p[1] for p in vertices)-min(p[1] for p in vertices) > .018
        for x,y,z in vertices:
            if vertical:
                run = math.hypot(x-vertices[0][0],z-vertices[0][2])
                uvs.append((run/2.1+offset,y/1.5+offset*.7))
            else:
                uvs.append((x/3.8+offset,-z/3.8+offset*.7))

    def inset(points, distance):
        # Intersection of adjacent offset edges with a bounded miter at acute angles.
        normals = []
        for a,b in zip(points[-1:]+points[:-1],points):
            length = max(math.dist(a,b),1e-8)
            normals.append(((a[1]-b[1])/length,(b[0]-a[0])/length))
        result = []
        for (x,z),a,b in zip(points,normals,normals[1:]+normals[:1]):
            scale = distance/max(.45,1+a[0]*b[0]+a[1]*b[1])
            result.append((x+(a[0]+b[0])*scale,z+(a[1]+b[1])*scale))
        return result

    def block(ring,top,base,bevel,brightness):
        x,z = ring[0]
        seed = math.sin(123.4*x+531.7*z)*4712.7 % 1
        brightness *= .906+.19*seed
        inner = inset(ring,bevel)
        cap = [(x,top,z) for x,z in inner]
        if len(cap) == 4:
            face(cap[::-1],brightness,seed)
        else:
            for tri in module._earclip(inner):
                face([cap[k] for k in reversed(tri)],brightness,seed)
        lip = [(x,top-bevel,z) for x,z in ring]
        for i,a in enumerate(lip):
            b = lip[i-1]
            face([a,b,cap[i-1],cap[i]],brightness*1.18,seed)
            face([b,a,(a[0],base,a[2]),(b[0],base,b[2])],brightness*1.04,seed)

    for tile in plan['flags']:
        block(tile,.2,.18,.006,1.35)
    for ring in plan['curbs']:
        # CCW road faces have sidewalk on their right, including reversed island rings.
        outer = inset(ring[:-1],-plan['depth'])
        for i,(a,b) in enumerate(zip(ring,ring[1:])):
            length = math.dist(a,b)
            if length < .01:
                continue
            count = max(1,round(length/.98))
            def along(a,b,s):
                return (a[0]+(b[0]-a[0])*s,a[1]+(b[1]-a[1])*s)
            for j in range(count):
                start = (j+.005*count/length)/count
                end = (j+1-.005*count/length)/count
                c,d = outer[i],outer[(i+1)%len(outer)]
                block([along(a,b,end),along(a,b,start),along(c,d,start),along(c,d,end)],
                      .204,.048,min(.013,length*.09),1.29)
    prim = module._mesh(stage,path+'/Stonework',points,counts,indices)
    UsdGeom.Imageable(prim).CreatePurposeAttr('render')
    pv = UsdGeom.PrimvarsAPI(prim)
    pv.CreatePrimvar('st',types.TexCoord2fArray,'vertex').Set(Vt.Vec2fArray.FromNumpy(np.asarray(uvs,np.float32)))
    pv.CreatePrimvar('shade',types.FloatArray,'uniform').Set(Vt.FloatArray.FromNumpy(np.asarray(shades,np.float32)))
    bind(prim,'Stone')
    return bind


def hardware(stage,root,module,kind,bind):
    def boxes(name,parts,look):
        prim = module._mesh(stage,root+'/'+name,*module._prism(parts))
        bind(prim,look)

    if kind == 'Tactile':
        boxes('Plate',[(-.585,.585,0,.009,-.265,.265)],'Iron')
        points,counts,indices = [],[],[]
        for i in range(17):
            for j in range(7):
                x,z = (i-8)*.068,(j-3)*.068
                start = len(points)
                for radius,y in ((.017,.009),(.011,.016)):
                    for k in range(8):
                        angle = k*math.pi/4
                        points.append((x+radius*math.cos(angle),y,z+radius*math.sin(angle)))
                for k in range(8):
                    a,b = start+k,start+(k+1)%8
                    indices.extend([a,a+8,b+8,b])
                    counts.append(4)
                indices.extend(range(start+15,start+7,-1))
                counts.append(8)
        bind(module._mesh(stage,root+'/Studs',points,counts,indices),'Steel')
    elif kind == 'Base':
        boxes('Shoe',[(-.165,.165,0,.037,-.165,.165)],'Iron')
        boxes('Bolts',[(x-.017,x+.017,.037,.062,z-.017,z+.017)
                       for x in (-.12,.12) for z in (-.12,.12)],'Steel')
    else:
        boxes('Frame',[(-.34,.34,0,.005,-.25,.25)],'Iron')
        boxes('Inset',[(-.318,.318,.005,.007,-.228,.228)],'Recess')
        if kind == 'Grate':
            boxes('Bars',[(x,x+.022,.007,.012,-.22,.22) for x in np.linspace(-.31,.29,15)]
                  + [(-.31,.31,.007,.012,-.018,.018)],'Iron')
        else:
            boxes('Lid',[(-.305,.305,.007,.01,-.212,.212)],'Steel')
            boxes('Slots',[(x-.046,x+.046,.01,.012,z-.012,z+.012)
                           for x in (-.23,.23) for z in (-.155,.155)],'Recess')


def cook(lop):
    city = lop.inputs()[0]
    root = city.evalParm('city_root').rstrip('/')
    width = city.evalParm('sidewalk')
    if width <= 0 or not city.evalParm('lay_roads'):
        return
    worker = Path(lop.evalParm('planner'))
    interpreter = lop.evalParm('interpreter')
    stage = lop.editableStage()
    roads, originals, details = [], [], []
    tiles = stage.GetPrimAtPath(root+'/Tiles')
    if not tiles:
        return
    for tile in tiles.GetChildren():
        transport = tile.GetChild('Transport')
        if not transport:
            continue
        walks = transport.GetChild('Sidewalks')
        if walks:
            originals.append(walks)
        if transport.GetChild('Details'):
            details.append(transport.GetChild('Details'))
        streets = transport.GetChild('Streets')
        if not streets:
            continue
        for street in streets.GetChildren():
            if street.GetCustomDataByKey('metropolaris:kind') != 'road':
                continue
            points = np.asarray(UsdGeom.Mesh(street).GetPointsAttr().Get())
            if len(points) >= 4:
                if np.ptp(points[:,1]) > .01:
                    raise hou.NodeWarning('Detailed sidewalks require a level street plan.')
                roads.append(points[:,[0,2]].reshape(2,-1,2).round(4).tolist())
    if not originals or not roads:
        return
    if city.evalParm('terrain_relief') > 0:
        raise hou.NodeWarning('Detailed sidewalks require a level street plan.')
    request = json.dumps(dict(roads=roads,width=width)).encode()
    key = hashlib.sha256(request).hexdigest()
    saved = lop.cachedUserData('sidewalk_plan')
    if saved and saved[0] == key:
        plan = saved[1]
    elif key == lop.userData('layout_key'):
        plan = json.loads(zlib.decompress(base64.b64decode(lop.userData('layout_data'))))
        lop.setCachedUserData('sidewalk_plan',(key,plan))
    elif interpreter and worker.is_file():
        env = {k:v for k,v in os.environ.items() if k not in ('PYTHONHOME','PYTHONPATH')}
        process = subprocess.run([interpreter,'-I',str(worker)],input=request,capture_output=True,
                                 env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if process.returncode:
            raise hou.NodeError(process.stderr.decode(errors='replace')[-1200:])
        plan = json.loads(process.stdout)
        lop.setCachedUserData('sidewalk_plan',(key,plan))
    else:
        raise hou.NodeWarning('Street layout changed. Using City sidewalks. Set Python with Shapely 2.1 to rebuild the detailed paving.')
    path = root+'/SidewalkKit'
    module = city.hdaModule()

    def slab(name, triangles, height, purpose):
        points, counts, indices = [], [], []
        for tri in triangles:
            indices.extend(range(len(points),len(points)+3))
            counts.append(3)
            points.extend((x,height,z) for x,z in reversed(tri))
        edges = plan['proxy_edges'] if purpose == 'proxy' else plan['edges']
        for ring in ([] if name == 'Apron' else edges):
            for a,b in zip(ring,ring[1:]):
                indices.extend(range(len(points),len(points)+4))
                counts.append(4)
                points.extend([(a[0],height,a[1]),(b[0],height,b[1]),(b[0],0,b[1]),(a[0],0,a[1])])
        prim = module._mesh(stage,path+'/'+name,points,counts,indices)
        mesh = UsdGeom.Mesh(prim)
        mesh.CreatePurposeAttr(purpose)
        mesh.CreateDisplayColorAttr([(.45,.43,.4)])
        if name == 'Apron':
            mesh.CreateDisplayColorAttr().Set([(.055,.055,.06)])
            road = stage.GetPrimAtPath(root+'/Looks/road')
            if road:
                UsdShade.MaterialBindingAPI.Apply(prim).Bind(UsdShade.Material(road))
            coords = np.asarray([(x,-z) for x,y,z in points],np.float32)
            UsdGeom.PrimvarsAPI(prim).CreatePrimvar('st',Sdf.ValueTypeNames.TexCoord2fArray,
                'vertex').Set(Vt.Vec2fArray.FromNumpy(coords))
            for key, value in [('mk_lane',(3.25,0.,0.)), ('mk_f',(0.,0.,0.))]:
                UsdGeom.PrimvarsAPI(prim).CreatePrimvar(key,Sdf.ValueTypeNames.Float3,'constant').Set(Gf.Vec3f(*value))
        elif purpose == 'render':
            bind(prim,'Joint')

    bind = paving(stage,path,module,plan)
    if plan['apron']:
        slab('Apron',plan['apron'],.059,'default')
    slab('Proxy',plan['proxy'],.2,'proxy')
    slab('Paving',plan['surface'],.18,'render')
    for prim in originals:
        UsdGeom.Imageable(prim).MakeInvisible()
    pi = UsdGeom.PointInstancer.Define(stage,path+'/Modules')
    pi.CreatePurposeAttr('render')
    prototypes, ids, positions, scales, rotations = {}, [], [], [], []

    def place(code, part, position, scale, rotation):
        key = (code,part)
        if key not in prototypes:
            proto = UsdGeom.Xform.Define(stage,path+'/Modules/Prototypes/'+code+'_'+str(part)).GetPrim()
            hardware(stage,str(proto.GetPath()),module,code,bind)
            prototypes[key] = len(prototypes)
            pi.CreatePrototypesRel().AddTarget(proto.GetPath())
        ids.append(prototypes[key])
        positions.append(position)
        scales.append(scale)
        rotations.append(rotation)

    for code,part,(x,z),(dx,dz),sx,sz in plan['pieces']:
        if code not in ('Tactile','Cover','Grate'):
            continue
        angle = -.5*math.atan2(dz,dx)
        y = .2
        place(code,part,(x,y,z),(sx,1.,sz),Gf.Quath(math.cos(angle),0,math.sin(angle),0))
    signals = stage.GetPrimAtPath(root+'/Merged/Signals')
    if signals and signals.IsActive():
        for pos in UsdGeom.PointInstancer(signals).GetPositionsAttr().Get():
            place('Base',0,pos,(1,1,1),Gf.Quath(1))
    merged = stage.GetPrimAtPath(root+'/Merged/Details')
    if merged:
        details.append(merged)
    for prim in details:
        if not prim.IsActive() or UsdGeom.Imageable(prim).ComputeVisibility() == 'invisible':
            continue
        old = UsdGeom.PointInstancer(prim)
        for target in old.GetPrototypesRel().GetTargets():
            if target.name == 'tactile':
                UsdGeom.Imageable(stage.GetPrimAtPath(target)).MakeInvisible()
    pi.CreateProtoIndicesAttr(ids)
    pi.CreatePositionsAttr(positions)
    pi.CreateScalesAttr(scales)
    pi.CreateOrientationsAttr(rotations)
    pi.GetPrim().SetCustomDataByKey('moduleCount',len(ids))


cook(hou.pwd())
