"""Plain names for nodes, in English and Spanish, from the names a script gives its shapes.

A script calls things ``cyl``, ``win`` or ``bore_cut``. The dictionary spells those out and
says them in Spanish, with the Spanish order and gender: ``outer ring`` is ``anillo
exterior``, ``hook lip`` is ``labio de gancho``. A word it does not know is left out, and a
name with nothing left is called by what the node makes. No name is ever half translated.
"""

from __future__ import annotations

import re

#: Short spellings, and words that say something about the code and not about the shape.
_SPELLED = dict(pair.split("=") for pair in """
cyl=cylinder blk=block chan=channel cav=cavity win=window prof=profile bot=bottom scr=screw
thr=thread col=column seg=segment horiz=horizontal vert=vertical center=centre ctr=centre
cb=counterbore cbore=counterbore csk=countersink cs=countersink tor=torus ped=pedestal rect=rectangle
poly=polygon tri=triangle ret=return puck=disc lan=network bin=box walls=wall holes=hole tabs=tab
bores=bore slots=slot legs=leg ears=ear posts=post pins=pin cutters=cutter jaws=jaw arms=arm ribs=rib
fingers=finger pockets=pocket hooks=hook rails=rail pads=pad feet=foot teeth=tooth pegs=peg fins=fin
pillars=pillar troughs=trough mounts=mount standoffs=standoff bosses=boss notches=notch grooves=groove
ridges=ridge windows=window vents=vent studs=stud lugs=lug wings=wing spokes=spoke vanes=vane
steps=step ledges=ledge barbs=barb beads=bead screws=screw ports=port prongs=prong lobes=lobe
gussets=gusset ramps=ramp slits=slit rods=rod bars=bar plates=plate rings=ring caps=cap clips=clip
stops=stop keys=key bumps=bump cells=cell shelves=shelf discs=disc disk=disc disks=disc tubes=tube
fillets=fillet sock=socket setscrew=setscrew trap=trapezoid hex=hexagon oct=octagon wp= build= make= add=
safe= model= tool= set= solid= to= and= on= z= y= x= a= b= h= p= l= c= t= f= d= w= xy= xz= yz= all=
extrude= extruded= revolve= up= down= multi= stack= union= combined= combo= geometry= shape= obj=
obround=slot stadium=slot cutout=opening aperture=opening bearing=bearing topper=top base=base
""".split())  # noqa: E501

_NOUNS = {}
for _line in """
bore hueco m|slot ranura f|ring anillo m|hole agujero m|plate placa f|box caja f|cutter cortador m
base base f|cylinder cilindro m|block bloque m|pocket cavidad f|cut corte m|clip clip m|bar barra f
arm brazo m|cap tapa f|hook gancho m|lip labio m|boss resalte m|clamp abrazadera f|rib nervio m
mount soporte m|disc disco m|post poste m|socket casquillo m|cavity cavidad f|neck cuello m
tab pestaña f|bracket escuadra f|eye ojal m|channel canal m|screw tornillo m|notch muesca f
collar collarín m|foot pie m|thread rosca f|hub cubo m|fillet redondeo m|flange brida f|holder portador m
mouth boca f|tube tubo m|slab losa f|rail riel m|body cuerpo m|pin pasador m|rod varilla f|stem vástago m
cup copa f|groove surco m|wedge cuña f|window ventana f|adapter adaptador m|shaft eje m|cradle cuna f
head cabeza f|lid tapa f|web alma f|tip punta f|spine lomo m|loop lazo m|grip agarre m|slit hendidura f
pad almohadilla f|end extremo m|tray bandeja f|bolt perno m|wall pared f|corner esquina f|cone cono m
leg pata f|finger dedo m|barrel barril m|ear oreja f|frame marco m|blade hoja f|side lado m|handle mango m
pair par m|recess rebaje m|shell cáscara f|drill perforación f|shank caña f|bridge puente m|band banda f
stand soporte m|panel panel m|core núcleo m|ridge cresta f|plug tapón m|seat asiento m|stop tope m
stud espárrago m|strap correa f|prism prisma m|jaw mordaza f|sleeve manguito m|snap broche m|stub muñón m
throat garganta f|dome domo m|port puerto m|skirt faldón m|wheel rueda f|cable cable m|edge borde m
knuckle nudillo m|rim borde m|shoulder hombro m|face cara f|profile perfil m|coupler acoplador m
relief alivio m|bead cuenta f|bank banco m|root raíz f|saddle silleta f|riser elevador m|tongue lengüeta f
fence cerca f|beam viga f|column columna f|gauge calibre m|guard guarda f|lock seguro m|ramp rampa f
peg clavija f|setscrew prisionero m|dovetail cola_de_milano f|spring resorte m|lug orejeta f
insert inserto m|row fila f|spacer separador m|curl rizo m|tail cola f|comb peine m|shelf repisa f
key llave f|trough canaleta f|centre centro m|extrusion perfil m|opening abertura f|barb arpón m
marker marcador m|anchor ancla f|gusset cartela f|pipe tubo m|nut tuerca f|prong púa f|segment segmento m
torus toro m|strip tira f|belt cinturón m|ball bola f|pole poste m|entry entrada f|organizer organizador m
funnel embudo m|support apoyo m|yoke horquilla f|lever palanca f|knob perilla f|capsule cápsula f|cam leva f
trim recorte m|tilt inclinación f|bump bulto m|countersink avellanado m|guide guía f|manifold colector m
vent respiradero m|desk escritorio m|nose nariz f|hinge bisagra f|button botón m|case estuche m|cover cubierta f
magnet imán m|catch pestillo m|drain desagüe m|crossbar travesaño m|rectangle rectángulo m|spigot espiga f
grommet pasacables m|wing ala f|spreader separador m|phone teléfono m|caddy organizador m|bearing rodamiento m
opener abridor m|cage jaula f|slider corredera f|rack estante m|grid rejilla f|upstand reborde m
ledge repisa f|counterbore caja_de_tornillo f|lobe lóbulo m|cleat cornamusa f|toggle fiador m
envelope envolvente f|bellows fuelle m|exit salida f|tower torre f|dock base f|cross cruz f|step escalón m
hanger colgador m|drop caída f|boot bota f|cord cordón m|nub botón m|flexure flexión f|keyhole ojo_de_llave m
chamber cámara f|connector conector m|vane aleta f|polygon polígono m|dust polvo m|kerf corte m|pan bandeja f
rivet remache m|rotor rotor m|gap separación f|scallop festón m|scoop cuchara f|buckle hebilla f|stake estaca f
nozzle boquilla f|tag etiqueta f|fork horquilla f|pulley polea f|hose manguera f|pedestal pedestal m|tee te f
tie amarre m|stay tirante m|tensioner tensor m|floor piso m|holster funda f|cheek mejilla f|puller tirador m
chamfer chaflán m|bench banco m|jig plantilla f|orifice orificio m|wire alambre m|paddle paleta f|nest nido m
deck cubierta f|depth profundidad f|pack paquete m|bushing buje m|strike cerradero m|card tarjeta f
lead entrada f|cushion cojín m|slide corredera f|arc arco m|bezel bisel m|inlet entrada f|housing carcasa f
straw popote m|jar frasco m|stirrup estribo m|divider divisor m|bird ave f|pillar pilar m|standoff separador m
plunger émbolo m|bowl tazón m|line línea f|louvre rejilla f|fin aleta f|staff asta f|carriage carro m
void vacío m|carrier portador m|feed alimentación f|pilot guía f|fill relleno m|section sección f
switch interruptor m|nipple niple m|flute estría f|light luz f|piece pieza f|servo servo m|tooth diente m
triangle triángulo m|trapezoid trapecio m|hexagon hexágono m|octagon octágono m|sphere esfera f
network red f|return retorno m|wrench llave f|coil bobina f|cell celda f|spoke rayo m|crown corona f
gear engrane m|spindle husillo m|motor motor m|axle eje m|battery batería f|tank tanque m|shield escudo m
bulb foco m|lamp lámpara f|lens lente f|mirror espejo m|pen pluma f|pencil lápiz m|bottle botella f|can lata f
hand mano f|palm palma f|thumb pulgar m|waist cintura f|heel talón m|toe punta f|sole suela f|button botón m
needle aguja f|spool carrete m|bobbin bobina f|chain cadena f|link eslabón m|rope cuerda f|lattice celosía f
trunk tronco m|brim ala f|liner forro m|pattern patrón m|stave duela f|roller rodillo m|drum tambor m
clearance holgura f|land plano m|spout pico m|valve válvula f|seal sello m|gasket junta f|filter filtro m
screen malla f|basket canasta f|label etiqueta f|tile loseta f|hull casco m|keel quilla f|mast mástil m
rosette roseta f|stop tope m|clevis horquilla f|trunnion muñón m|elbow codo m|knee rodilla f|cut corte m
quarter cuarto m|half mitad f|top parte_superior f|bottom parte_inferior f|front frente m|back respaldo m
""".strip().replace("\n", "|").split("|"):  # noqa: E501
    _en, _es, _gender = _line.split()
    _NOUNS[_en] = (_es.replace("_", " "), _gender)

#: Describing words: Spanish for a masculine and for a feminine noun.
_ADJECTIVES = {}
for _line in """
outer exterior exterior|inner interior interior|upper superior superior|lower inferior inferior
low bajo baja|high alto alta|left izquierdo izquierda|right derecho derecha|female hembra hembra
male macho macho|round redondo redonda|rounded redondeado redondeada|flat plano plana|through pasante pasante
square cuadrado cuadrada|double doble doble|dual doble doble|twin gemelo gemela|single único única
triple triple triple|angled inclinado inclinada|tilted inclinado inclinada|turned girado girada
long largo larga|wide ancho ancha|tall alto alta|thin delgado delgada|big grande grande|small pequeño pequeña
split partido partida|open abierto abierta|closed cerrado cerrada|rigid rígido rígida|fixed fijo fija
vertical vertical vertical|horizontal horizontal horizontal|straight recto recta|tapered cónico cónica
adjustable ajustable ajustable|central central central|upright vertical vertical|simple sencillo sencilla
compact compacto compacta|blank en_bruto en_bruto|offset desplazado desplazada|slotted ranurado ranurada
hollow hueco hueca|main principal principal|first primer primera|second segundo segunda|curved curvo curva
mid medio media|middle medio media|radial radial radial|axial axial axial|rear trasero trasera
knurled moleteado moleteada|threaded roscado roscada|solid macizo maciza
""".strip().replace("\n", "|").split("|"):  # noqa: E501
    _en, _m, _f = _line.split()
    _ADJECTIVES[_en] = (_m.replace("_", " "), _f.replace("_", " "))

_MADE = {"box": "block", "cylinder": "cylinder", "sphere": "sphere", "cone": "cone",
         "torus": "ring", "extrude": "block", "revolve": "round body", "loft": "blend",
         "sweep_helix": "thread", "hole": "hole", "shell": "shell", "fillet": "rounded body",
         "chamfer": "bevelled body", "cut": "body", "union": "body"}
_MADE_ES = {"round body": "cuerpo redondo", "blend": "transición", "rounded body":
            "cuerpo redondeado", "bevelled body": "cuerpo achaflanado"}
_KINDS = {"": ("{}", "{}"), "outline": ("Outline: {}", "Contorno: {}"),
          "blank": ("Unplaced: {}", "Sin colocar: {}"), "cut": ("Cut: {}", "Corte: {}"),
          "join": ("Joined: {}", "Unión: {}"), "part": ("Part of: {}", "Parte de: {}")}


def spoken(stem: str) -> list[str]:
    """The words of a script's name that say what a shape is, spelled out."""
    out = []
    for word in re.findall(r"[A-Za-z]+", stem.replace("_", " ")):
        word = word.lower()
        word = _SPELLED.get(word, word)
        if word in _NOUNS or word in _ADJECTIVES:
            if not out or out[-1] != word:
                out.append(word)
    return out


def spanish(words: list[str]) -> str:
    nouns = [w for w in words if w in _NOUNS]
    head, gender = _NOUNS[nouns[-1]]
    said = [head]
    said += [_ADJECTIVES[w][gender == "f"] for w in words if w not in _NOUNS]
    for noun in reversed(nouns[:-1]):
        said.append(f"de {_NOUNS[noun][0]}")
    return " ".join(said)


def named(stem: str, made: str) -> tuple[str, str]:
    words = spoken(stem)
    if not any(w in _NOUNS for w in words):
        plain = _MADE.get(made, "body")
        about = [w for w in words if w in _ADJECTIVES] if plain in _NOUNS else []
        if plain == "body" or not about:
            return plain, _MADE_ES.get(plain) or _NOUNS[plain][0]
        words = [*about, plain]
    words = words[-3:]
    if not any(w in _NOUNS for w in words):
        words = [w for w in spoken(stem) if w in _NOUNS][-1:]
    # English says the thing last, whatever order the script's name had.
    last = max(i for i, w in enumerate(words) if w in _NOUNS)
    words = [w for i, w in enumerate(words) if i > last] + words[:last + 1]
    return " ".join(words), spanish(words)


class Labels:
    """The label of each node, numbered where two would read the same."""

    def __init__(self, parts: dict):
        self.parts, self.used = parts, {}

    def __call__(self, node, stem: str, kind: str, output: bool) -> dict:
        both = self.parts.get(stem) if output or kind else None
        if both is None:
            made = node.type if not node.type.startswith("profile_") else "extrude"
            both = named(stem, made)
        en, es = (form.format(word) for form, word in zip(_KINDS[kind], both, strict=True))
        en, es = en[:1].upper() + en[1:], es[:1].upper() + es[1:]
        count = self.used[en] = self.used.get(en, 0) + 1
        return {"en": en, "es": es} if count == 1 else {"en": f"{en} {count}",
                                                        "es": f"{es} {count}"}


def part_names(manifest: dict) -> dict[str, tuple[str, str]]:
    """What the manifest already calls each part, where it says so in both languages."""
    out = {}
    for part in manifest.get("parts") or []:
        label = part.get("label")
        if isinstance(label, dict) and label.get("en") and label.get("es"):
            out[part["id"]] = (label["en"], label["es"])
    return out
