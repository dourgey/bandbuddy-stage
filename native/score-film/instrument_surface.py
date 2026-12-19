"""OpenGL 3.3 surface shaders for the BandBuddy millimetre-scale GLBs."""

SHADOW_VS = """
#version 330
uniform mat4 mvp;
in vec3 vertex;
void main() { gl_Position = mvp * vec4(vertex, 1.0); }
"""

SHADOW_FS = """
#version 330
void main() {}
"""

SURFACE_VS = """
#version 330
uniform mat4 model, vp;
uniform bool stringMesh;
uniform vec2 vibration;
uniform sampler2D wires;
uniform float scaleLength, pixelSlope;
in vec3 vertex, normal;
in vec2 uv;
out vec3 position, worldN;
out vec2 texcoord;
out float excitation;
out vec2 disc;
void main() {
    vec4 p = model * vec4(vertex, 1.0);
    disc = vertex.xy * vibration.y;
    if (vibration.y > 0. && vertex.z > -2.) {
        float drumMode=max(0.,1.-dot(disc,disc));
        p.xyz+=model[2].xyz * vibration.x * drumMode * drumMode;
    }
    worldN = mat3(model) * normal;
    texcoord = uv;
    excitation = 0.0;
    if (stringMesh) {
        // All strings share one buffer. Positions and amplitudes vary per
        // frame. Their shadows query the same centreline in the fragment pass.
        vec4 line = texelFetch(wires, ivec2(vertex.xy), 0);
        p.xyz = vec3(vertex.z, line.xy);
        float pixelSize = abs((vp * p).w) * pixelSlope;
        // Keep extremely thin treble strings at least one sample wide.
        p.xyz += normal * max(line.z, pixelSize * .55);
        excitation = line.w;
    }
    position = p.xyz;
    gl_Position = vp * p;
}
"""

SURFACE_FS = """
#version 330
uniform sampler2D colorTex, surfaceTex, wires;
uniform sampler2DShadow keyMap, bounceMap;
uniform mat4 keyVP, bounceVP;
uniform vec3 eye, keyDir, rimColor, kickColor, screenRight;
uniform vec2 lightField;
vec3 rim, kick;
uniform vec4 tint;
uniform vec4 finish; // metalness, roughness, clear coat, micro relief
uniform int paintKind;
uniform sampler2D bodyMask;
uniform vec3 paintCenter, paintMid, paintEdge;
uniform vec4 paintParams; // metalness, roughness, grain strength, burst
uniform float time, shadowScale, scaleLength;
uniform int wireCount, markerCount;
uniform bool stringMesh, kit, membrane;
uniform vec2 vibration;
uniform mat4 model;
uniform vec4 pulses[10]; // xyz strike point, w decay
uniform vec3 cue;
uniform vec2 keyLight;
in vec3 position, worldN;
in vec2 texcoord;
in float excitation;
in vec2 disc;
out vec4 fragColor;

const vec2 shadowOffsets[8] = vec2[8](
    vec2(.23,.11), vec2(-.46,.12), vec2(.15,-.55), vec2(.38,.53),
    vec2(-.76,-.33), vec2(.83,-.4), vec2(-.42,.85), vec2(.88,.35));

float visibility(sampler2DShadow shadow, mat4 lightVP, vec3 n, float spread) {
    // Normal offset addresses acne at grazing light angles. Keep the
    // kernel in physical units so macro views do not swim during a dolly.
    vec3 p = position + n * shadowScale * (.16 + .16 * spread);
    vec3 s = (lightVP * vec4(p,1.0)).xyz * .5 + .5;
    if (any(lessThan(s,vec3(0.0))) || any(greaterThan(s,vec3(1.0)))) return 1.;
    vec2 pixel = spread / vec2(textureSize(shadow, 0));
    s.z -= .00008 * spread;
    float vis = 0.;
    for (int i=0;i<8;i++) vis += texture(shadow, vec3(s.xy+shadowOffsets[i]*pixel, s.z));
    return vis * .125;
}

vec3 projectedShade(vec3 p) {
    if (abs(p.y) > 39. || p.x < 0. || p.x > scaleLength || p.z < -6.)
        return vec3(1.);
    float lit = 1.;
    float occ = 1.;
    float du = (p.x / scaleLength * (textureSize(wires,0).x - 1) + .5) / textureSize(wires,0).x;
    for(int i=0;i<wireCount;i++) {
        vec3 l = texture(wires, vec2(du,(float(i)+.5)/float(wireCount))).xyz;
        float gap = l.y - p.z;
        float spread = l.z + .12 * gap;
        if (gap > 0.) {
            float offset = abs(p.y - l.x + gap * keyDir.y / keyDir.z);
            lit *= smoothstep(.25 * spread, 1.7 * spread + .08, offset) * .90 + .1;
            occ *= .62 + .38*smoothstep(0., 1.35*l.z+gap, abs(p.y-l.x));
        }
    }
    return vec3(lit,occ,1.);
}

// Analytical reflections of rectangular light panels, convolved with a
// roughness-dependent footprint. Directions are in the instrument frame.
// Moving camera and stage lights make highlights travel across the lacquer.
float panel(vec3 r, vec3 center, vec2 extent, float tilt, float blur) {
    vec3 c = normalize(center);
    vec3 x = normalize(cross(vec3(0.,1.,0.),c));
    vec3 y = cross(c,x);
    float z = dot(r,c);
    vec2 q = vec2(dot(r,x),dot(r,y)) / max(.01,z);
    float cs=cos(tilt), sn=sin(tilt);
    q = abs(mat2(cs,sn,-sn,cs)*q);
    vec2 hw = max(extent, vec2(blur));
    vec2 f = 1. - smoothstep(hw - blur, hw + blur, q);
    vec2 weight = f * extent / hw;
    return weight.x * weight.y * smoothstep(0.,.2,z);
}

vec3 studio(vec3 r, float rough) {
    float b = .006 + rough * rough * 1.15;
    float sweep = .21 * sin(.47*time);
    vec3 ice = vec3(.77,.87,1.);
    vec3 ivory = vec3(1.,.92,.79);
    vec3 col = mix(vec3(.006,.009,.02), vec3(.074,.09,.115), .5+.5*r.z);
    col += ice * 2.2 * panel(r,vec3(-.265,.28,1.),vec2(.13,.37),.34,b);
    col += ivory * 2.9 * panel(r,vec3(.28,.1,1.),vec2(.026,.31),-.49,b);
    col += ivory * 3.8 * panel(r,vec3(-.09,-.20,1.),vec2(.5,.033),.12,b);
    col += ice * 3.4 * panel(r,vec3(.08,.59,1.),vec2(.79,.069),-.13,b);
    col += kick * 6. * panel(r,vec3(.86+sweep,.04,1.),vec2(.068,1.02),-.09,b);
    col += rim * 4.3 * panel(r,vec3(-1.,-.14,.31+sweep),vec2(.31,1.25),.14,b);
    col += ivory * 3.6 * panel(r,vec3(-.38,-.63,1.),vec2(.72,.074),.17,b);
    col += rim * 6.7 * panel(r,vec3(.04,1.,-.05+sweep),vec2(1.3,.18),-.07,b);
    col += kick * 4.8 * panel(r,vec3(.91,.18,-.41),vec2(.45,1.),.3,b);
    col += kick * 3.1 * panel(r,vec3(.27,-1.,-.51),vec2(.81,.19),-.25,b);
    col += ice * .69 * panel(r,vec3(.03,-.39,-1.),vec2(.9,.8),.13,b);
    // Narrow reflections of the moving bank above the stage. A different
    // angle at either end of the fretboard gives the moving shot parallax.
    float along = (position.x - (kit?0.:320.)) / (kit?1550.:830.);
    float pan = .31*sin(time*.58)-along*.52;
    col += rim*5.5*panel(r,vec3(pan,.17,1.),vec2(.68,.014),.26,b);
    col += kick*3.9*panel(r,vec3(-.22+pan,-.09,1.),vec2(.023,.32),.48,b);
    return col;
}

float sq(float x) { return x*x; }
float pow5(float x) { return sq(sq(x))*x; }
vec3 ggx(vec3 n, vec3 v, vec3 l, vec3 f0, float rough, vec3 diffuse) {
    float nl = max(0.,dot(n,l)), nv = max(.001,dot(n,v));
    vec3 h = normalize(l+v);
    float nh = max(0.,dot(n,h)), vh = max(0.,dot(v,h));
    float a2 = sq(sq(rough));
    float D = a2 / sq(1. - sq(nh)*(1.-a2));
    float ggV = nl * sqrt(sq(nv)*(1.-a2)+a2);
    float ggL = nv * sqrt(sq(nl)*(1.-a2)+a2);
    vec3 F = f0 + (1.-f0)*pow5(1.-vh);
    vec3 spec = F * D * .29/max(.001,ggV+ggL);
    return (.31831 * nl) * ((1.-F) * diffuse + spec);
}

// Filmic shoulder that protects wood grain and coloured stage lighting
// while pulling only the brightest metal glints towards white.
vec3 displayColor(vec3 x) {
    x = max(x - .0025, vec3(0.));
    float peak = max(max(x.x,x.y),x.z);
    if(peak > .4) {
        float compressed = 1. - .36 / (peak+.2);
        x *= compressed/peak;
        x = mix(x,vec3(compressed),1.-1./(.067*(peak-compressed)+1.));
    }
    return pow(max(x,vec3(0.)),vec3(.454545));
}

// Replace the pigment below the clear coat. Preserve contact shadows,
// exposed wood and the real material's gloss variation in linear light.
void repaint(inout vec3 base, vec3 orm, inout float metal, inout float rough, inout float coat) {
    float coverage = 1.;
    float grain = 1.;
    float band = 1.;
    float micro = 0.;
    float lightness = dot(base, vec3(.2126,.7152,.0722));
    if (paintKind == 1 || paintKind == 2 || paintKind == 7) {
        // LP gold top, Tele ash top or Precision Bass. The red-channel
        // silhouette follows each model's real horns and body contours.
        if (paintParams.w > 0.) {
            band = texture(bodyMask, (position.xy-vec2(256.,-256.))/vec2(768.,512.)).r;
            band = smoothstep(.56,.985,band);
        }
        if (paintKind == 1) {
            // Only the intact gold lacquer contains bronze powder.
            coverage = smoothstep(.07,.63,orm.b);
            grain = lightness/.29;
            micro = orm.g-.30;
        } else if (paintKind == 2) {
            // The roughness channel also records chipped lacquer on ash.
            coverage = 1.-smoothstep(.36,.53,orm.g);
            grain = lightness/.415;
            micro = orm.g-.30;
        }
        if (paintParams.w > 0. && paintKind != 2) {
            // Faint growth rings beneath the transparent stain.
            vec2 p = position.xy - vec2(256.,-256.);
            p.y += 6.*sin(.016*p.x + .04*p.y) + 1.2*sin(.046*p.x-.11*p.y);
            grain *= .73 + .54*texture(bodyMask,p/vec2(768.,512.)).g;
            if (paintKind == 1) {
                // Gentle bookmatched curl across the carved maple cap.
                vec2 flame = vec2(abs(position.y),position.x);
                flame.y += .085*flame.x + 3.3*sin(.045*flame.y+.036*flame.x);
                grain *= .56 + .88*texture(bodyMask,flame/vec2(300.,420.)).g;
            }
        }
    } else if (paintKind == 3) {
        band = 0.; // Tele side and back
    } else if (paintKind == 4) {
        // Re-stain the bookmatched PRS maple, including the dark rim.
        float flame = sqrt(dot(base,vec3(.55,.45,0.)));
        band = smoothstep(.055,.83,flame);
        grain = (.78+.38*flame)*smoothstep(0.,.15,flame);
        micro = orm.g-.226;
    } else if (paintKind == 5) {
        grain = lightness/.866; // JEM body, including its pickup shadows
    } else if (paintKind == 6) {
        // White edge geometry is shared with the JEM headstock and cover.
        coverage = step(250., position.x);
    } else if (paintKind == 8) {
        // Shell UVs run along the depth of each drum including the kick.
        grain = mix(1.,pow(base.b/.224,.74),paintParams.z);
        band = 1.-abs(2.*texcoord.y-1.);
    } else if (paintKind == 9) {
        coverage = smoothstep(.012,.17,base.r-base.g);
        grain = .36+.92*base.r;
    }
    if (paintParams.x > .2) {
        // Flakes are anchored to the finish, fading below a pixel in wide shots.
        vec2 p = paintKind == 8 ? texcoord*vec2(550.,176.) : position.xy*2.;
        float visible = 1.-smoothstep(.45,1.95,max(fwidth(p.x),fwidth(p.y)));
        vec3 hash = fract(floor(p).xyx*vec3(.1031,.1030,.0973));
        hash += dot(hash,hash.yzx+33.33);
        float flake = fract((hash.x+hash.y)*hash.z)-.5;
        grain *= 1.+visible*flake*.44;
        micro += visible*flake*.16;
    }
    vec3 pigment = mix(paintEdge,paintMid,smoothstep(.0,.48,band));
    pigment = mix(pigment,paintCenter,smoothstep(.37,1.,band));
    base = mix(base,pigment*clamp(grain,.025,1.8),coverage);
    metal = mix(metal,paintParams.x,coverage);
    rough = mix(rough,clamp(paintParams.y+micro,.10,.84),coverage);
    coat = mix(coat,.69,coverage);
}

void main() {
    vec3 n=normalize(worldN);
    if (vibration.y>0.) {
        // Analytic slope of the tensioned head's clamped radial mode.
        float slope=4.*vibration.x*vibration.y*max(0.,1.-dot(disc,disc));
        n=normalize(n+mat3(model)*vec3(disc*slope,0.));
    }
    if (!gl_FrontFacing) n=-n;
    vec3 v=normalize(eye-position);
    vec3 albedo=texture(colorTex,texcoord).rgb * tint.rgb;
    vec3 orm=texture(surfaceTex,texcoord).rgb;
    float metal=finish.x*orm.b;
    float rough=clamp(finish.y*orm.g,.07,1.);
    float lacquer=finish.z;
    if (paintKind!=0) repaint(albedo,orm,metal,rough,lacquer);
    if (finish.w!=0.) {
        // Screen derivatives reconstruct the height gradient in model mm.
        vec3 dp1=dFdx(position),dp2=dFdy(position);
        vec3 t1=cross(dp2,n),t2=cross(n,dp1);
        float det=dot(dp1,t1);
        float height = dot(albedo,vec3(.21,.72,.07)) * finish.w;
        vec3 grad=t1*dFdx(height)+t2*dFdy(height);
        n=normalize(n - sign(det)*grad/max(.00001,abs(det)));
    }
    float winding = 0.;
    if (stringMesh && texcoord.y>=0.) {
        // Derivative filtering prevents temporal aliasing of the winding
        // whenever the helix projects smaller than a pixel.
        float helix=texcoord.x + texcoord.y;
        winding=cos(6.2831853*helix)*(1.-smoothstep(.06,.46,fwidth(helix)));
        albedo*=.82-.24*winding;
        n=normalize(n+vec3(.085*winding,0.,0.));
    }

    float nv=max(.001,dot(n,v));
    // The two side banks stay fixed in stage space across all split-screen panels.
    // Turn the specular colour with the surface normal, including on a vertical guitar.
    rim = rimColor;
    kick = kickColor;
    vec3 sideLight = vec3(0.);
    if (lightField.y > 0.) {
        float u = lightField.x + gl_FragCoord.x * lightField.y;
        float facing = dot(n,screenRight);
        float balance = smoothstep(.22,.78,u + .20*facing);
        sideLight = mix(rimColor,kickColor,balance);
        rim = mix(rimColor,sideLight,.84);
        kick = mix(kickColor,sideLight,.84);
    }
    vec3 r=reflect(-v,n);
    vec3 f0=mix(vec3(.037),albedo,metal);
    vec3 diffuse=albedo*(1.-metal);
    float key=visibility(keyMap,keyVP,n,1.7);
    float bounce=visibility(bounceMap,bounceVP,n,2.65);
    float ao=mix(.57,1.,bounce)*mix(.75,1.,key);
    if (!kit && !stringMesh && wireCount>0) {
        vec3 shade=projectedShade(position);
        key*=shade.r;
        ao*=shade.g;
    }
    vec3 indirect = mix(vec3(.020,.024,.031),vec3(.117,.132,.166),.5+.5*n.z);
    vec3 hue = kit ? vec3(1.,.86,.69) : vec3(1.,.87,.72);
    vec3 outLight=diffuse*indirect*ao;
    if (lightField.y > 0.) {
        float grazing = sq(1.-nv);
        outLight += sideLight*ao*(.15*diffuse + .31*grazing);
    }
    float wash = (position.x + .47*position.y - (kit?0.:370.))/(kit?1090.:530.);
    float sweep = exp(-6.2*sq(wash-.62*sin(time*.54)));
    outLight += key*hue*(kit?1.78:1.82)*(.78+.39*sweep)*ggx(n,v,keyDir,f0,max(.28,rough),diffuse);
    vec3 side=normalize(vec3(1.,-.62,.21));
    outLight += (.21+.79*bounce)*kick*1.12*ggx(n,v,side,f0,max(.29,rough),diffuse);
    vec3 edge = normalize(vec3(-.55,1.,-.31+.12*sin(.61*time)));
    outLight += rim*4.55*ggx(n,v,edge,f0,max(.21,rough),diffuse);
    vec3 env=studio(r,rough);
    vec3 F=f0+(max(vec3(1.-rough),f0)-f0)*pow5(1.-nv);
    outLight += ao * env * F * (.70-.54*rough);
    if (lacquer>0.) {
        float coat=lacquer*(.046+.95*pow5(1.-nv));
        outLight=mix(outLight, studio(r,.105)*ao, coat);
    }
    // Glancing, stage-coloured Fresnel edge to separate dark wood from haze.
    outLight += mix(kick,rim,.5+.5*n.y)*pow(1.-nv,3.0)*.17;
    if (stringMesh) {
        // An unresolved cylindrical highlight has to be integrated across
        // the pixel. Otherwise its specular glints strobe during rack focus.
        float blur = smoothstep(.16,.78,length(fwidth(worldN)));
        vec3 silk = vec3(.30,.28,.25)+.18*mix(kick,rim,.5+.5*n.y);
        silk *= (.75 + .36*sweep - .27*winding);
        outLight = mix(outLight,silk,.92*blur);
        outLight += cue * excitation * .34;
    }
    vec3 marker = vec3(0.);
    if (keyLight.x>0.) {
        float falloff = .19+.81*smoothstep(6.,123.,-position.y);
        float light = keyLight.x * falloff * (.48+.52*max(0.,n.z));
        outLight = mix(outLight, cue*vec3(1.65,1.02,.81), light*.78);
        outLight += cue*light*.60;
    }
    if (keyLight.y>0.) outLight += keyLight.y*albedo;
    float coverage = 0.;
    for(int i=0;i<markerCount;i++) {
        vec4 a=pulses[i];
        float d=distance(a.xyz,position)/(kit?72.:7.2);
        outLight += cue*a.w*(kit?.34:.67)*exp(-d*d*1.6);
        if (membrane) {
            // A pulse painted in world millimetres stays on the struck
            // membrane under foreshortening and is occluded by the stick.
            float w=max(.019,fwidth(d));
            float delta=abs(d-(1.24-.90*a.w));
            float band=1.-smoothstep(.017,.041+w,delta);
            float line=1.-smoothstep(.006,.021+w,delta);
            marker+=a.w*(.27*pow(cue,vec3(.455))*band+vec3(.87)*line);
            coverage=max(coverage,a.w*band);
        }
    }
    fragColor=vec4(displayColor(outLight*.83)*(1.-coverage*.81)+marker,tint.a);
}
"""

PULSE_VS = """
#version 330
uniform mat4 vp;
uniform float pixelSlope, aspect, spring;
uniform vec3 center;
uniform vec2 size;
out vec2 uv;
void main() {
    uv=vec2(gl_VertexID&1, (gl_VertexID>>1)&1)*2.-1.;
    gl_Position=vp*vec4(center,1.);
    vec2 radius=max(vec2(size.x),size.y*pixelSlope*gl_Position.w)*vec2(1./aspect,1.);
    // Apply the rebound after the minimum screen-space size, so a distant
    // full-instrument view still shows the change in radius.
    gl_Position.xy+=uv*radius*(1.+.34*spring)*length(vec3(vp[0].y,vp[1].y,vp[2].y));
}
"""

PULSE_FS = """
#version 330
uniform vec3 cue;
uniform float phase, spring;
in vec2 uv;
out vec4 fragColor;
void main() {
    float d=length(uv);
    float width=max(fwidth(d)*.72,.019);
    // The outer ring moves farther than the bright centre. Keeping the
    // centre lit makes even a quick rebound read as one continuous note.
    float arc=.44*(1.+.41*spring);
    float ring=1.-smoothstep(.027,.027+width,abs(d-arc));
    float hot=1.-smoothstep(.145,.25+width,d*(1.+.18*spring));
    float radial=exp(-5.*d*d)*(1.+.40*spring);
    vec3 c=pow(cue,vec3(.55));
    vec3 light=(.59*c+.35)*ring + c*.35*radial + hot*(.66*c+.83);
    fragColor=vec4(light*(1.-phase),0.);
}
"""

RUG_VS = """
#version 330
uniform mat4 vp;
out vec3 world;
void main() {
    vec2 corner = vec2(gl_VertexID&1,(gl_VertexID>>1)&1)*2.-1.;
    world = vec3(vec2(72.,404.) + corner*vec2(2260.,1710.), -1.);
    gl_Position = vp*vec4(world,1.);
}
"""
RUG_FS = """
#version 330
uniform sampler2DShadow keyMap, bounceMap;
uniform vec3 rim, kick;
uniform mat4 keyVP, bounceVP;
in vec3 world;
out vec4 fragColor;
float fibers(vec2 p) {
    vec3 q=fract(p.xyx*vec3(.113,.103,.107));
    q+=dot(q,q.yzx+33.33);
    return fract((q.x+q.y)*q.z);
}
float lamp(sampler2DShadow lampMap, mat4 proj, float spread) {
    vec3 q=(proj*vec4(world,1.)).xyz*.5+.5;
    float guard=1.-smoothstep(.46,.50,max(abs(q.x-.5),abs(q.y-.5)));
    if (guard<=0.) return 1.;
    vec2 v=vec2(1.,0.);
    float result=0.;
    for(int i=0; i<16; i++){
        vec2 uv=q.xy+v*spread*sqrt((float(i)+.1)/16.);
        result+=texture(lampMap,vec3(uv,q.z-.00035));
        v=mat2(-.737369,-.67549,.67549,-.737369)*v;
    }
    return mix(1.,result/16.,guard);
}
void main() {
    vec2 p=(world.xy-vec2(72.,404.))/vec2(1120.,799.);
    vec2 q=p*p;
    float r=pow(dot(q,q),.25);
    float alpha=1.-smoothstep(.84,1.75,r);
    if (alpha<.001) discard;
    float key=lamp(keyMap,keyVP,.0035);
    float fillLight=lamp(bounceMap,bounceVP,.011);
    vec2 kickZone=(world.xy-vec2(108.,566.))/vec2(237.,406.);
    float contact=1.-.85*exp(-dot(kickZone,kickZone));
    vec3 c=mix(rim,kick,smoothstep(-.8,.84,p.x));
    vec3 carpet=(.042+.085*key+.042*fillLight)*(.47+.53*c);
    carpet*=contact*(1.-.26*r);
    // Anchor the felt to the stage, with smooth interpolation during pans.
    vec2 cell = world.xy / 3.6;
    vec2 base = floor(cell), fraction = smoothstep(vec2(0.),vec2(1.),fract(cell));
    float grain=mix(mix(fibers(base),fibers(base+vec2(1.,0.)),fraction.x),
                    mix(fibers(base+vec2(0.,1.)),fibers(base+vec2(1.)),fraction.x),fraction.y);
    carpet*=.88+.24*grain;
    fragColor=vec4(carpet,alpha);
}
"""
