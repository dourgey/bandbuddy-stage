"""Procedural concert lighting for Score Film. No external environment maps."""

from functools import lru_cache

import moderngl
import numpy as np

from lighting import PRESETS


def _noise_map():
    """Periodic octave noise, including its broad curl for the smoke advection."""
    n = 512
    rng = np.random.default_rng(47)
    layers = np.zeros((n, n, 4), "f4")
    for i in range(3, 10):
        k = 1 << i
        noise = rng.random((k, k), dtype=np.float32)
        indices = np.arange(n, dtype=np.int32) * k
        lo, hi = indices // n, (indices // n + 1) % k
        u = (indices % n).astype("f4") / n
        u = u * u * (3 - 2 * u)
        blend = noise[:, lo] * (1 - u) + noise[:, hi] * u
        field = blend[lo] * (1 - u[:, None]) + blend[hi] * u[:, None] - 0.5
        for channel, amplitude in enumerate((0.85, 0.54, 0.27)):
            layers[:, :, channel] += field * amplitude ** (i - 3)
        layers[..., 3] += field * 0.12 ** (9 - i)
    return np.uint8(np.clip(layers * [134, 190, 216, 240] + 128, 0, 255)).tobytes()


_VERTEX = """
#version 330
out vec2 uv;
uniform vec4 region;
void main() {
    vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
    uv = region.xy + p * region.zw;
    gl_Position = vec4(p * 2. - 1., 1., 1.);
}
"""

_FRAGMENT = """
#version 330
in vec2 uv;
out vec4 outColor;
uniform vec3 keyColor, rimColor, fogColor;
uniform bool duo, aurora, sunset, violet, silver;
uniform float t, aspect, pulse, pixel;
uniform vec3 motion;
uniform sampler2D noiseMap;

float sq(float x) { return x*x; }
vec3 hash(vec2 p) {
    vec3 h = fract(vec3(p.xyx)*vec3(.1031, .1030, .0973));
    h += dot(h, h.yxz + 33.33);
    return fract((h.xxy + h.yzz)*h.zyx);
}

// Two advected noise fields distort a third rather than sliding a fixed
// texture in front of the stage. xy = high haze; z = ground mist.
vec3 mist(vec2 p) {
    vec2 v = vec2(t*.008, t*.003);
    mat2 rot = mat2(.80,.60,-.60,.80);
    vec2 a = texture(noiseMap, p*.263 - v).rg - .5;
    vec2 b = texture(noiseMap, rot*p*.413 + a*.061 + v.yx).rg - .5;
    float n = texture(noiseMap, p*.783 - v*.6 + b*.022).r;
    float low = texture(noiseMap, p*vec2(.31,.97) - v*1.24 + b*.038 + a*.031).g;
    return vec3(.54 + a.y*.65 + b.x*.30 + n*.15, .55 + b.y, low);
}

// Projected circular aperture with a soft lip, warm lens and off-axis bloom.
vec3 lamp(vec2 d, float radius, vec3 light, float blur) {
    float r = length(d);
    float aperture = sqrt(radius*radius + blur*blur);
    float b = min(aperture*.90, radius*.36 + pixel + blur*.13);
    float core = 1.-smoothstep(aperture-b, aperture+b, r);
    float lip = smoothstep(.57*aperture,aperture,r);
    float atten = radius/aperture;
    float halo = 1./(1. + sq(r/(radius*2.7+blur)));
    vec3 color = mix(light, vec3(1.), .33*atten);
    return color * (1.+lip*.48)*core * atten*atten * 3.4 + light * halo*atten*.39;
}

// Integrated cross-section of a soft spotlight. Mantle, hot core and
// individual missing slats from the source optics move as a single cone.
float shaft(vec2 p, vec2 axis, float spread, float seed, float blur) {
    float z = dot(p, axis);
    float x = dot(p, vec2(axis.y, -axis.x));
    float radius = .008 + spread*max(.0,z);
    float a = x/(radius + blur);
    float dist = z*1.75;
    float edge = smoothstep(-blur,.019+blur,z);
    float v = exp2(-a*a*1.9);
    float gobo = smoothstep(.0,2.,1.+sin(a*16.+seed*3.4)) * .20;
    gobo += smoothstep(.0,2.,1.+cos(a*6.+seed*2.4))*.16;
    float fade = 1./(1.8 + dist*dist*1.6 + z*2.);
    return edge*fade*(v*(.58+gobo) + exp2(-a*a*.26)*.11)*radius/(radius+blur);
}

float dust(vec2 p, float scale, float amount, float blur) {
    vec2 cell = p*scale;
    vec3 h = hash(floor(cell));
    vec2 delta = fract(cell) - (.13+h.xy*.74);
    float radius = (.00052 + blur*h.y)*scale;
    float aa = min(.10, (.0006 + pixel + blur*.29)*scale);
    float a = 1. - smoothstep(radius-aa,radius+aa,length(delta));
    return a*pow(h.z,5.)*amount;
}

// Back truss and the vertical side supports. A little defocus keeps
// rigging in the distance as the camera pulls in towards the subject.
float truss(vec2 p, float blur) {
    float h = abs(p.y), period = .075;
    float x = abs(fract(p.x/period)-.5);
    float edge = max(abs(h-.023) - .0014, 0.);
    float crossbar = abs(p.y+(x-.25)*.092);
    float b = blur + .0015;
    return (.0015/b)*(exp2(-sq(edge/b)) +
        exp2(-sq(crossbar/b)) * (1.-smoothstep(.018,.027+b,h)));
}

// Folded waves of light in the haze. Vary the curtain's height, colour and
// striation density independently, and reflect the same folds below the deck.
vec3 curtain(vec2 p, float blur) {
    float x = p.x + .15*p.y;
    float wave = sin(5.7*x + .34*t) + .48*sin(10.6*x - .21*t);
    float y = p.y - .152 - .088*wave;
    float v = x*.48 + .028*wave + .026*t;
    float threads = texture(noiseMap,vec2(v,.17 + .036*y)).g;
    float folds = texture(noiseMap,vec2(v*2.71,.425 + .047*y)).b;
    float glow = exp2(-sq(y/(.045+blur))) * .19 + exp2(-sq((y-.055)/.19)) * .13;
    float veil = smoothstep(-.03-blur,.05+blur,y)*exp2(-sq(y/.34));
    float hue = smoothstep(-.82,.86,sin(3.1*x-.20*t)+1.65*y);
    vec3 ink = mix(keyColor,rimColor,hue);
    return ink*(glow + veil*(.035+.17*folds))*(.16+threads*threads*1.26);
}

void main() {
    vec2 pos = (uv-.5)*vec2(aspect, 1.);
    float macro = motion.z;
    float tilt = motion.y*.071;
    vec2 drift = vec2(motion.x*min(.13, aspect*.13), tilt);
    vec2 p = pos/(1.+.20*macro) + drift;
    float span = mix(.315,.83,smoothstep(.55,1.83,aspect));
    float focus = .0021 + pixel*.67 + .020*macro;
    float narrow = 1.-smoothstep(.6,1.5,aspect);
    float flash = (1.+pulse*.33)*(1.-narrow*.45);

    vec3 smoke = mist(p + drift*.12);
    float height = p.y + .273;
    float wet = 1. - smoothstep(-.014-focus,.004+focus,height);
    float fogLine = exp2(-sq((height - .01 - (smoke.z-.5)*.126)/.092));
    float exposure = .002 + .011 * fogLine;
    float fog = max(.06,.81*smoke.x+.13*smoke.z - .07);
    vec3 color = fogColor * (exposure*fog*(1.-.85*wet));
    float trusses = truss(p-vec2(.02,.433),focus);
    trusses += truss(p.yx-vec2(.0,span*.85),focus);
    trusses += truss(p.yx+vec2(.0,span*.85),focus);
    float steel = smoothstep(.08,.76,abs(p.x/span));
    color += vec3(.009,.011,.015)*trusses*(1.-wet)*steel;

    // Perspective lookup for the rough floor. Grazing-angle reflections
    // stretch vertically, broken up by fine horizontal machining marks.
    float depth = .21/max(.21, .21-height);
    vec2 floorUv = vec2((p.x+drift.x*(1.-depth))*depth,depth);
    vec4 surface = texture(noiseMap, floorUv*vec2(.93,3.1));
    float rough = texture(noiseMap, floorUv*vec2(.28,.8)).r;
    float scatter = (surface.g-.5)*.054 + (surface.a-.5)*.079;
    float shine = .12 + .34*rough + .52*surface.a + .48*surface.r;
    vec2 mirror = vec2(p.x + scatter, abs(height)-.273);
    color += vec3(.0014,.0022,.0045)*wet*shine;

    // Shared coordinates keep the backdrop continuous across split-screen cameras.
    float beat = 1. + .18*pulse;
    float house = 1.;
    if (duo) {
        // A wide wash from each wing keeps the centre soft even on portrait shots.
        float wing = abs(uv.x-.5)*2.;
        float wash = (.018+.125*wing*wing)*(.67+.33*smoke.y);
        color += vec3(wash*fog*beat*(1.-.60*wet));
        color += vec3(.042*wing*fogLine*smoke.y*beat);
        house = 1.19;
    } else if (aurora) {
        vec3 veil = curtain(mix(p,mirror,wet),focus+.07*wet);
        color += veil*(.36+.92*fog)*mix(1.,.28*shine,wet)*beat;
        house = .38;
    } else if (sunset) {
        float x = p.x + .05*sin(.17*t);
        float horizon = height - .106;
        float core = exp2(-sq(horizon/.107)-sq(x/.57));
        vec3 heat = mix(rimColor,keyColor,exp2(-sq(x/.54)-sq(horizon/.31)));
        color += heat*(.39*core+.16*exp2(-sq(horizon/.275)))*fog*beat*(1.-.93*wet);
        color += keyColor*exp2(-sq((mirror.x+scatter)/.32))*shine*wet*.115;
        house = .65;
    } else if (silver) {
        // An overhead white follow spot and its moving, foreshortened pool.
        float aim = span*.32*sin(.52*t);
        vec2 d = p - vec2(-.10*span,.548);
        vec2 axis = normalize(vec2(aim,-1.));
        float poolX = d.x - aim*.821 + scatter*.35;
        float cone = shaft(d,axis,.29,2.,focus) + .27*shaft(d,axis,.18,5.,focus);
        float pool = exp2(-sq(poolX/.25)-sq((height+.067)/.054));
        color += keyColor*beat*(1.78*fog*cone*(1.-wet)+.22*pool*shine*wet);
        house = .135;
    } else if (violet) {
        house = .42;
    }

    for (int side=0;side<2;side++) {
        float s = float(side);
        float signX = s*2.-1.;
        vec2 q = vec2(p.x*signX, p.y);
        vec3 key = side==0 ? keyColor : rimColor;
        vec3 rim = side==0 ? rimColor : keyColor;
        if (duo) rim = key;
        float off = .4 + s*5.;
        float pan = sin(.674*t + off);
        float roll = sin(.468*t + off*.86);
        vec3 sky = vec3(0.);
        vec3 rig = vec3(0.);
        vec3 pools = vec3(0.);

        // Side wash from just outside the proscenium.
        vec2 d = q - vec2(span*1.18,.51 - s*.075);
        vec2 axis = normalize(vec2(-.76-.21*roll,-1.));
        sky += key*shaft(d,axis,.142 - s*.036,3.+off,focus)*.81;
        sky += key*shaft(d,normalize(axis+vec2(-.124,.09)),.028,6.+off,focus)*.27;
        sky += key * (.015/(1.+dot(d,d)*19.));

        // Overhead movers on a pair of trusses.
        for (int i=0; i<3; i++) {
            float k=float(i);
            vec2 at = vec2(span*(.90-k*.097), .383-.036*s);
            vec2 offset = q-at;
            float aim = (-.29+.21*pan-.25*k)*mix(1.,.48,narrow);
            vec2 beam = normalize(vec2(aim,-1.));
            float power = .63+.37*sin(.89*t+off+k*.42);
            vec3 lampColor = mix(key,rim,.09*k);
            float light = shaft(offset,beam,.053+.006*k,off+k,focus);
            sky += lampColor * light * power*.91;
            rig += lamp(offset,.011, lampColor,focus)*power*.56;

            // Project the end of each cone onto the stage deck. Perspective
            // squashes the footprints into moving pools of grazing light.
            float y = (.029+k*.016)*(1.+roll*.30);
            float dx = offset.x - aim*(at.y+.273+y);
            float r = .055 + k*.012 + focus;
            float hit = exp2(-sq((dx+scatter*.57)/r)-sq((height+y)/(r*.30)));
            float wash = exp2(-sq(dx/(r*1.63))-sq((height+y)/(r*.86)));
            pools += lampColor * power * (.086*hit + .027*wash);
        }

        // Pin spots on the distant upstage truss.
        vec2 rear = q - vec2(span*.395,.334+.019*s);
        float pitch = .047-narrow*.021;
        if (abs(rear.y)<.16 && abs(rear.x)<.24) {
            float falloff = 1.-smoothstep(.09,.16,abs(rear.y));
            falloff *= 1.-smoothstep(.152,.24,abs(rear.x));
            for (int i=-2;i<=2;i++) {
                float k = float(i);
                float gain = (.24+.22*sin(k*7.+s+1.1*t)) * falloff;
                vec2 d0 = rear - vec2(k*pitch,0.);
                rig += lamp(d0,.0049,rim,focus+.004)*gain;
            }
        }
        rig += lamp(q-vec2(span*.245,.396),.009,key,focus)*.56;
        sky += key * shaft(q-vec2(span*.245,.396),
                normalize(vec2(.52+.25*pan,-1.)),.044,s+3.,focus)*.091;

        // Low angled floor lamps with reflected cones.
        vec2 low = vec2(span*.82, -.22);
        vec2 floorAxis = normalize(vec2(-.72-.17*roll,1.));
        vec2 delta = q-low;
        vec2 refl = vec2(mirror.x*signX,mirror.y)-low;
        sky += rim*shaft(delta,floorAxis,.104,off+4.,focus)*.28;
        sky += rim * exp2(-dot(delta,delta)*46.)*.048;
        rig += lamp(delta,.012,rim,focus);
        rig += lamp(delta+vec2(.046,0.),.009,rim,focus)*.43;

        float spec = exp2(-sq((refl.x+.019)/(.067-.13*min(height,.0))));
        spec *= .12 + exp2(-sq((height+.049)/.11));
        float stripe = exp2(-sq((refl.x+.005)/.014));
        vec3 reflection = rim*(stripe*.10+spec*.125) + pools;
        reflection += rim*shaft(refl,floorAxis,.20,off,.043)*.29;
        reflection += key*exp2(-sq((refl.x-.077)/.144))*.023;

        // Backline bulbs. Irregular banks fade in on independent circuits.
        vec2 upstage = q-vec2(span*.56, -.225);
        float space = .035-narrow*.015;
        if (abs(upstage.x)<.26 && height<.18) {
            float falloff = (1.-smoothstep(.166,.26,abs(upstage.x)));
            float flare = 1.-smoothstep(.106,.18,height);
            for (int i=-3;i<=3;i++) {
                float k = float(i);
                float gain = (.18 + .15*sin(k*4.74 + off + t*.80))*falloff;
                vec3 hue = mix(key,rim,smoothstep(-3.,3.,k));
                vec2 b = upstage - vec2(k*space,0.);
                rig += lamp(b,.005,hue,.005+focus)*gain*flare;
                reflection += hue*gain*exp2(-sq((b.x+scatter)/.017)-sq(height/.14))*.050;
            }
        }
        float streak = exp2(-sq(delta.y/.0017)-sq(delta.x/.27));
        color += house*flash * ((sky*fog + rig*(.64+.36*smoke.x))*(1.-wet)
            + reflection*shine*wet*.88 + rim*streak*.025);
        color += house*key*fogLine*exp2(-sq((q.x-span*.59)/.37)) * .015 * sq(smoke.z);

        if (violet) {
            // Symmetric moving fans in the haze, with a reflected shaft on the floor.
            vec2 origin = vec2(span*.80,-.244);
            vec2 beamPos = mix(q,vec2(mirror.x*signX,mirror.y),wet)-origin;
            vec3 fan = vec3(0.);
            for (int i=0; i<5; i++) {
                float k = float(i);
                float lean = (.23 + .28*k + .20*pan + .078*k*roll)*span*1.52;
                vec2 dir = normalize(vec2(-lean,1.));
                float extent = dot(beamPos,dir);
                float width = .0027 + .011*max(0.,extent) + .48*focus + wet*.023;
                float line = dot(beamPos,vec2(dir.y,-dir.x))/width;
                float ray = (exp2(-sq(line))+.18*exp2(-.058*sq(line)));
                ray *= smoothstep(-.01,.02,extent)*exp2(-sq(extent/.74));
                fan += mix(key,vec3(.79,.59,1.),.115*k)*ray*(.57+.18*sin(t*1.42+off+k));
            }
            color += beat*fan*fog*mix(1.,.16*shine,wet);
            color += key*exp2(-dot(beamPos,beamPos)*168.)*.32*beat;
        } else if (sunset) {
            // A bank of amber footlights spreading behind the instruments.
            vec2 source = q-vec2(span*.64,-.207);
            float fan = 0.;
            for (int i=0; i<4; i++) {
                float k = float(i);
                vec2 dir = normalize(vec2((k*.43-.82+.16*pan)*span,1.));
                fan += shaft(source,dir,.056,.71*k,focus);
            }
            color += mix(keyColor,rimColor,.32)*beat*fog*fan*.54*(1.-wet);
        }
    }
    if (duo) {
        // Re-light crossover beams in the colour of their side of the stage.
        // Use full-image X, independent of orbit, model position or tile count.
        vec3 ink = mix(keyColor,rimColor,smoothstep(.24,.76,uv.x));
        float power = max(max(color.r,color.b),color.g);
        ink /= max(max(ink.r,ink.b),ink.g);
        color = power*mix(ink,vec3(1.),.018 + .44*smoothstep(.18,1.9,power));
    }
    // Suspended particles on three focal planes.
    vec2 flow = vec2(-t*.014, -.01*t);
    float motes = dust(pos + drift*.73 + flow, 22., .22, .00035);
    motes += dust(pos + drift*1.26 + flow.yx*1.3, 13., .19, .002);
    motes += dust(pos + drift*2.07 - flow*.62, 6., .055, .009);
    color += (.12+color*3.)*motes;
    // Soft shoulder, then sRGB-style encoding. Composite in display space.
    color = max(vec3(.0), color*.79 - .00065);
    color = color*(1.+color*.22)/(1.+color);
    color = sqrt(color) + vec3(.008,.010,.016);
    outColor = vec4(clamp(color,0.,1.),1.);
}
"""


class Stage:
    def __init__(self, ctx):
        self.ctx = ctx
        self.program = ctx.program(vertex_shader=_VERTEX, fragment_shader=_FRAGMENT)
        self.vao = ctx.vertex_array(self.program, [])
        self.noise = ctx.texture((512, 512), 4, _noise_map())
        self.noise.build_mipmaps()
        self.noise.filter = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR)
        self.program["noiseMap"] = 0

    def draw(self, t, aspect, style, pulse, motion, size, region=(0, 0, 1, 1)):
        self.ctx.disable(moderngl.DEPTH_TEST | moderngl.CULL_FACE | moderngl.BLEND)
        key, rim, fog = PRESETS[style].stage
        for name in ("duo", "aurora", "sunset", "violet", "silver"):
            self.program[name].value = style == name
        for name, value in (
            ("keyColor", key),
            ("rimColor", rim),
            ("fogColor", fog),
            ("t", t),
            ("aspect", aspect),
            ("pulse", pulse),
            ("motion", tuple(motion)),
            ("pixel", 1.0 / size[1]),
            ("region", region),
        ):
            self.program[name].value = value
        self.noise.use(0)
        self.vao.render(vertices=3)

    def release(self):
        self.vao.release()
        self.program.release()
        self.noise.release()


# A floor reflection is only needed on the full-instrument hero cameras.
# Project the true silhouette, including the strap button on vertical takes.
@lru_cache(maxsize=5)
def _hull(model):
    from concert import ASSETS
    from instruments import _read_glb, _pose

    data, _, accessor = _read_glb(ASSETS / "models" / (model + ".glb"))
    positions = []
    for node in data["nodes"]:
        if "mesh" not in node:
            continue
        transform = _pose(node)
        for primitive in data["meshes"][node["mesh"]]["primitives"]:
            xyz = accessor(primitive["attributes"]["POSITION"])
            positions.append(xyz @ transform[:3, :3].T + transform[:3, 3])
    xyz = np.vstack(positions)
    # A coarse millimetre grid removes duplicate vertices from seams and
    # makes the footprint stable even on densely tessellated hardware.
    _, keep = np.unique(np.rint(xyz / 4.0).astype("i2"), axis=0, return_index=True)
    return np.ascontiguousarray(np.column_stack((xyz[keep], np.ones(len(keep)))).T, "f4")


def foot(model, vp):
    """Return the projected footprint in bottom-left screen coordinates."""
    if model not in ("lp", "tele", "prs", "jem", "bass"):
        return 0.5, 0.0
    vertices = _hull(model)
    clip = np.einsum("ij,jk->ik", np.asarray(vp, "f4")[[0, 1, 3]], vertices)
    x, y = clip[:2] / clip[2]
    bottom = y.min()
    # Centre the shadow continuously, even when different vertices become
    # the lowest as the camera rolls. The mirror plane still uses the minimum.
    w = np.square(np.maximum(0.0, 0.118 + bottom - y))
    center = (x * w).sum() / w.sum()
    return 0.5 + 0.5 * float(center), 0.5 + 0.5 * float(bottom)


FLOOR = """
uniform int footCount;
uniform vec3 feet[8];

vec2 floorNoise(vec2 p) {
    vec3 q = fract(p.xyx * vec3(.1031,.1030,.0973));
    q += dot(q,q.yzx+33.33);
    return fract((q.xx+q.yz)*q.zy);
}

// Depth isolates the instrument from the stage. The reflection is compressed
// in perspective and grows rougher with distance from the contact plane.
vec3 ground(vec3 c, vec2 uv, float amount, vec2 foot) {
    float plane = min(.213, foot.y-.003);
    if (amount<=.0 || uv.y>plane+.061 || plane<=.005 ||
        textureLod(zbuf,uv,0.).r < .99999) return c;
    vec2 size = vec2(textureSize(lens,0));
    float ratio = size.x/size.y;
    float h = plane - uv.y;
    float altitude = foot.y-plane;
    float nearFloor = exp2(-altitude*7.);
    vec2 d = vec2((uv.x-foot.x)*ratio, h);
    vec2 shade = d / vec2(.18+altitude,.031+altitude*.4);
    vec2 occlu = d / vec2(.098+altitude,.009+altitude*.35);
    float shadow = exp2(-dot(shade,shade))*.42 + exp2(-dot(occlu,occlu))*.35;
    shadow *= smoothstep(-.061,-.014,h);
    vec3 result = c * (1.-nearFloor*shadow);
    if (h>.0) {
        vec2 cells = uv * vec2(283.*ratio, 936.);
        vec2 jitter = floorNoise(floor(cells));
        vec2 wave = floorNoise(vec2(floor(cells.x*.27), floor(cells.y*.63)))-.5;
        float blur = .004 + h*.32;
        float lod = max(1.,log2(blur*size.y*.59));
        vec2 center = vec2(uv.x,plane + h*1.17);
        center.x += (wave.x*.49 + (jitter.y-.5)*.98)*blur/ratio;
        center.y += wave.y*blur*.50;
        vec2 v = vec2(cos(6.283*jitter.x),sin(6.283*jitter.x));
        vec3 reflection = vec3(0.);
        for (int i=0; i<12; ++i) {
            float radius = sqrt((float(i)+.5)/12.);
            vec2 pt = center + v * radius * blur * vec2(.80/ratio,1.82);
            if (textureLod(zbuf,pt,0.).r < .99999) {
                vec3 sampleColor = textureLod(lens,pt,lod).rgb;
                reflection += sampleColor*sampleColor;
            }
            v = mat2(-.737369,-.67549,.67549,-.737369)*v;
        }
        float fresnel = .180 * exp2(-h*18.) * nearFloor;
        float ripple = .69 + .39*jitter.x + .38*wave.x;
        float edge = smoothstep(.0,.008,h);
        result = sqrt(result*result + reflection*(fresnel*ripple*edge/12.));
    }
    return mix(c,result,amount);
}
"""
