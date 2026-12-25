"""Plain names for a garment's nodes, in English and Spanish, as a pattern cutter says them.

A node is called by the piece it belongs to and by what it is: ``Front: side seam``,
``Delantero: costura lateral``. The piece's name comes from the manifest, which has it in
both languages. The rest comes from the name the script gives the edge or the mark, word by
word through the dictionary below. A word it does not know is left out of both languages, and
a name with nothing left is called by what the node makes, so no name is half translated.
"""

from __future__ import annotations

import re

#: How scripts shorten things, and words that say something about the code only.
_SPELLED = dict(pair.split("=") for pair in """
cf=centre+front cb=centre+back l=left r=right center=centre bot=bottom sew=stitch sewn=stitch hw=hardware
topstitching=topstitch edgestitch=edge+stitch armscye=armhole scye=armhole sleevehead=cap topline=top+line
neckline=neckline outseam=side+seam inseam=inseam underseam=underarm+seam fishey=fisheye buttons=button
sleeves=sleeve pockets=pocket pleats=pleat darts=dart snaps=snap eyelets=eyelet hooks=hook straps=strap
stitches=stitch lines=line seams=seam folds=fold buttonholes=buttonhole circ=circle dia=diameter
hps=shoulder+point drawstring=drawcord zip=zipper waistline=waist+line hipline=hip+line sq=square
sh=shoulder attach=join len=length ln=length underarm=underarm wanted=target want=target armholes=armhole
qty=count num=count sides=side ends=end tips=tip width=width bows=bow elastics=elastic channels=channel pieces=piece edges=edge corners=corner notches=notch marks=mark
fingers=finger ribs=rib gussets=gusset gores=gore bands=band cups=cup rings=ring tabs=tab loops=loop
wingtip=wing+tip fingertip=finger+tip fingertips=finger+tip crossover=crossing width=width top=top
""".split())  # noqa: E501

#: English, Spanish, gender. The last one of a name is what it is; those before say of what.
_NOUNS = {}
for _line in """
seam costura f|line línea f|edge borde m|hem dobladillo m|neck cuello m|neckline escote m|armhole sisa f
shoulder hombro m|waist cintura f|cap copa_de_manga f|cuff puño m|crotch tiro m|underarm axila f
fold doblez m|end extremo m|centre centro m|cup copa f|inseam entrepierna f|sleeve manga f|yoke canesú m
pocket bolsillo m|collar cuello m|lapel solapa f|stand pie_de_cuello m|placket tapeta f|facing vista f
waistband pretina f|belt cinturón m|strap tirante m|tab lengüeta f|flap solapa f|dart pinza f|pleat pliegue m
gather frunce m|channel canal m|casing jareta f|topstitch pespunte m|stitch puntada f|button botón m
buttonhole ojal m|snap broche m|zipper cierre m|eyelet ojillo m|hook gancho m|buckle hebilla f|ring aro m
loop presilla f|cord cordón m|drawcord cordón_de_ajuste m|elastic elástico m|wire varilla f|bone ballena f
boning ballena f|busk busco m|clasp broche m|clip clip m|anchor anclaje m|placement posición f|guide guía f
opening abertura f|mouth boca f|slit abertura f|vent abertura f|slot ranura f|hole agujero m|tip punta f
point punto m|corner esquina f|crown copa f|brim ala f|visor visera f|hood capucha f|face cara f|head cabeza f
throat garganta f|nape nuca f|bust busto m|underbust bajo_busto m|chest pecho m|hip cadera f|thigh muslo m
knee rodilla f|calf pantorrilla f|ankle tobillo m|leg pierna f|foot pie m|heel talón m|toe punta_del_pie f
sole suela f|vamp pala f|instep empeine m|tongue lengüeta f|arm brazo m|elbow codo m|forearm antebrazo m
biceps bíceps m|bicep bíceps m|wrist muñeca f|hand mano f|thumb pulgar m|palm palma f|finger dedo m
back espalda f|front frente m|side costado m|rise tiro m|seat asiento m|fly bragueta f|gusset cuchilla f
gore nesga f|godet godet m|panel panel m|band banda f|hemband cenefa f|rib canalé m|binding ribete m
bias bies m|braid trencilla f|trim adorno m|fringe fleco m|border cenefa f|embroidery bordado m|lace encaje m
lacing agujeta f|quilt acolchado m|quilting acolchado m|patch parche m|label etiqueta f|bib peto m
apron delantal m|skirt falda f|bodice corpiño m|body cuerpo m|torso torso m|wing ala f|tail cola f
train cola f|cape capa f|girth contorno m|target medida_buscada f|marker trazo m|count cantidad f|ratio proporción f
pitch separación f|spacing separación f|size tamaño m|depth profundidad f|thickness grosor m|allowance margen m
span tramo m|chord cuerda f
coat abrigo m|jacket chaqueta f|vest chaleco m|lining forro m|shell exterior m
bag bolsa f|base base f|wall pared f|lid tapa f|handle asa f|webbing cincha f|divider divisor m|frame marco m
box caja f|board tabla f|plate placa f|stay refuerzo m|pad almohadilla f|padding relleno m|battery batería f
cable cable m|conduit conducto m|sensor sensor m|electrode electrodo m|led led m|magnet imán m|exit salida f
entry entrada f|lead entrada f|route recorrido m|run recorrido m|path trayecto m|join unión f|bar barra f
turn vuelta f|roll quiebre m|break quiebre m|gorge escote_de_solapa m|notch piquete m|mark marca f|rim orilla f
selvedge orillo m|grain hilo m|bow lazo m|tie cinta f|sash fajín m|wrap cruce m|overlap traslape m
underlap traslape_inferior m|closure cierre m|fastening cierre m|toggle palanca f|frog alamar m|knot nudo m
stud remache m|rivet remache m|drill perforación f|crease raya f|arc arco m|curve curva f|circle círculo m
apex vértice m|slope inclinación f|step escalón m|flare vuelo m|ruffle olán m|flounce volante m|tier olán m
tuck alforza f|pintuck alforza f|row fila f|column columna f|field campo m|zone zona f|area área f
window ventana f|outline contorno m|shape forma f|position posición f|space espacio m|gap separación f
clearance holgura f|ease holgura f|reach alcance m|drop caída f|height altura f|width ancho m|length largo m
diameter diámetro m|radius radio m|angle ángulo m|start inicio m|stop tope m|top parte_superior f
bottom parte_inferior f|quarter cuarto m|piece pieza f|strip tira f|tape cinta f|cloth tela f
fabric tela f|leather piel f|mesh malla f|fleece polar m|fur piel f|knit tejido m|saddle montura f|bone ballena f
socket casquillo m|hinge bisagra f|pivot pivote m|lever palanca f|spring resorte m|lattice celosía f
bellows fuelle m|catch pestillo m|keeper trabilla f|slider corredera f|hanger colgador m|cradle cuna f
ladder escalera f|wedge cuña f|chamfer chaflán m|bore hueco m|core núcleo m|ear oreja f|nose nariz f
eye ojo m|chin mentón m|brow frente f|spine columna f|scapula omóplato m|rail riel m|spur espuela f
belly vientre m|bladder depósito m|harness arnés m|holster funda f|flask cantimplora f|phone teléfono m
light luz f|motif motivo m|tile mosaico m|diamond rombo m|stripe raya f|check cuadro m|register registro m
crossing cruce m|racer espalda_nadadora f|raglan ranglán m|princess corte_princesa m|cowl escote_drapeado m
peak pico m|scallop festón m|stem tallo m|reinforcement refuerzo m|insert inserto m|cover cubierta f
hoop aro m|ruff gola f|peplum faldón m|epaulette charretera f|cargo cargo m|probe sonda f|weight peso m
""".strip().replace("\n", "|").split("|"):  # noqa: E501
    _en, _es, _gender = _line.split()
    _NOUNS[_en] = (_es.replace("_", " "), _gender)
#: Words the trade uses as they are, in either language.
_LOANS = frozenset("""dajin baerae furi himo aibiki dongjeong git chi maeeri maedeup randa greca alforza
rapacejo songket kali kente obi okumi eri sode sodeguchi godet jacquard argyle calado trencilla listado
welt jetted fisheye velcro molle""".split())  # noqa: E501

#: Describing words: English, Spanish masculine and feminine.
_ADJECTIVES = {}
for _line in """
front delantero delantera|back trasero trasera|side lateral lateral|upper superior superior|top superior superior
lower inferior inferior|bottom inferior inferior|under inferior inferior|inner interior interior
outer exterior exterior|left izquierdo izquierda|right derecho derecha|centre central central
free libre libre|open abierto abierta|closed cerrado cerrada|long largo larga|short corto corta|gathered fruncido fruncida
flat plano plana|round redondo redonda|curved curvo curva|straight recto recta|raw vivo viva
double doble doble|single sencillo sencilla|main principal principal|false falso falsa|hidden oculto oculta
adjustable ajustable ajustable|vertical vertical vertical|horizontal horizontal horizontal
diagonal diagonal diagonal|finished terminado terminada|exposed expuesto expuesta|elastic elástico elástica
rigid rígido rígida|printed impreso impresa|quilted acolchado acolchada|split partido partida|mid medio media
fore anterior anterior|hind posterior posterior|slant inclinado inclinada|wide ancho ancha|narrow angosto angosta
full completo completa|lasting de_montado de_montado|total total total|measured medido medida|extra adicional adicional|high alto alta|low bajo baja
fisheye doble doble|jetted ribeteado ribeteada|welt de_vivo de_vivo|buttonin de_botón de_botón
""".strip().replace("\n", "|").split("|"):  # noqa: E501
    _en, _m, _f = _line.split()
    _ADJECTIVES[_en] = (_m.replace("_", " "), _f.replace("_", " "))
#: The few that Spanish says first.
_BEFORE = {"half": ("medio", "media"), "first": ("primer", "primera"),
           "second": ("segundo", "segunda"), "third": ("tercer", "tercera")}
#: Words that are both: what they are when they stand alone among describing words.
_ALONE = {"edge": ("edge", ("borde", "m")), "mark": ("mark", ("marca", "f")),
          "point": ("point", ("punto", "m")), "line": ("line", ("línea", "f"))}
#: What is a place already, so that a point there needs no other word.
_PLACES = frozenset({"corner", "point", "end", "tip", "apex", "centre", "start", "stop", "anchor"})
#: What each kind of node says when its name says nothing.
_KINDS = {
    "point": ("corner", "esquina"), "line": ("line", "línea"), "curve": ("curve", "curva"),
    "bow": ("curve", "curva"), "path": ("line", "línea"), "marking": ("mark", "marca"),
    "either_edge": ("edge", "borde"), "value": ("number", "número"), "piece": ("piece", "pieza"),
}
_FIXED = {
    "piece": ("outline", "contorno"), "seam_allowance": ("seam allowance", "margen de costura"),
    "notches": ("notches", "piquetes"), "grain_line": ("grain line", "hilo de la tela"),
    "cut": ("how it is cut", "cómo se corta"), "either_piece": ("one of two", "una de dos"),
    "optional_piece": ("when it is used", "cuando se usa"),
}
_WHOLE = {"facts": ("About this pattern", "Datos del patrón"),
          "materials": ("Materials", "Materiales"),
          "refuse": ("What cannot be drawn", "Lo que no se puede trazar"),
          "fit": ("Drawn to measure", "Trazo a la medida")}
_ABOUT = {"measure": ("length of {}", "largo de {}"), "area": ("area", "área"),
          "along": ("place on {}", "lugar en {}")}


def spoken(name: str) -> list[str]:
    """The words of a script's name that say what a thing is, spelled out."""
    name = re.sub(r"\(.*?\)", " ", name)
    name = re.sub(r"([a-z])([A-Z])", r"\1 \2", name)
    out: list[str] = []
    for found in re.findall(r"[A-Za-z]+", name):
        word = found if len(found) == 1 and found.isupper() else found.lower()
        for said in _SPELLED.get(word.lower(), word).split("+"):
            if any(said.lower() in known for known in (_NOUNS, _ADJECTIVES, _LOANS, _BEFORE)) \
                    or said in ("a", "b", "A", "B"):
                said = said.upper() if len(said) == 1 else said
                if not out or out[-1] != said:
                    out.append(said)
    return out


def _spanish(things, about, letters) -> str:
    head, gender = things[-1]
    fits = gender == "f"
    said = [*(_BEFORE[a][fits] for a in about if a in _BEFORE), head,
            *(_ADJECTIVES[a][fits] for a in reversed(about) if a in _ADJECTIVES)]
    said += [f"de {word}" for word, _ in reversed(things[:-1])]
    return " ".join([*said, *letters])


def named(name: str, alone: str) -> tuple[str, str] | None:
    """A name in both languages, or None when it says nothing the dictionary knows.

    ``alone``: the word that carries a name of describing words only, as in "side edge"."""
    words = spoken(name)
    letters = [w for w in words if len(w) == 1]
    words = [w for w in words if len(w) > 1][-4:]
    if not words:
        return None
    if words in (["centre", "front"], ["centre", "back"]):
        about, things, solid = [words[1]], [("centro", "m")], ["centre"]
        return " ".join([*words, *letters]), _spanish(things, about, letters)
    # A word such as "front" describes when there is something for it to describe.
    solid = [w for w in words if w not in _ADJECTIVES and w not in _BEFORE]
    if not solid and words[-1] in ("centre", "elastic"):
        solid = [words[-1]]
    about = sorted((w for w in words if w not in solid), key=lambda w: w not in ("left", "right"))
    things = [_NOUNS.get(w, (w, "m")) for w in solid]
    # The thing is said last, whatever order the script's name had.
    if not solid or solid[-1] in _LOANS or alone == "point" and solid[-1] not in _PLACES:
        word, spanish = _ALONE[alone]
        solid, things = [*solid, word], [*things, spanish]
    return " ".join([*about, *solid, *letters]), _spanish(things, about, letters)


def _bare_label(label) -> tuple[str, str] | None:
    """What the manifest calls a piece, without its notes on how it is cut."""
    if not isinstance(label, dict) or not label.get("en") or not label.get("es"):
        return None
    out = []
    for said in (label["en"], label["es"]):
        said = re.split(r"\s+[—–]\s+", re.sub(r"\s*\(.*?\)", "", said))[0].strip()
        if not said:
            return None
        out.append(said)
    return tuple(out)


class Labels:
    """The label of each node, numbered where two would read the same."""

    def __init__(self, manifest: dict):
        self.pieces = {}
        for piece in manifest.get("pieces") or []:
            both = _bare_label(piece.get("label")) or named(piece["id"], "line")
            if both:
                self.pieces[piece["id"].replace("-", "_")] = tuple(s[:1].upper() + s[1:]
                                                                   for s in both)
        self.used: dict[str, int] = {}
        self.of: dict[str, tuple] = {}

    def _piece(self, piece):
        if piece not in self.pieces:
            both = named(piece, "line") or ("piece", "pieza")
            self.pieces[piece] = tuple(s[:1].upper() + s[1:] for s in both)
        return self.pieces[piece]

    def _said(self, kind, stem, piece, label, inputs):
        """The piece a node belongs to, if to one, and what the node is."""
        if kind in _WHOLE:
            return None, _WHOLE[kind]
        if kind in _ABOUT:
            whole, of = self.of.get(inputs.get("edge") or inputs.get("piece"),
                                    (None, ("a line", "una línea")))
            return whole, tuple(form.format(said)
                                for form, said in zip(_ABOUT[kind], of, strict=True))
        if kind == "seam":
            ends = [self.of[inputs[end]] for end in ("this_1", "that_1")]
            sides = [[f"{whole[n]}, {of[n]}" if whole else of[n] for whole, of in ends]
                     for n in (0, 1)]
            return ("Seam", "Costura"), (" with ".join(sides[0]), " con ".join(sides[1]))
        if kind in _FIXED:
            piece, what = piece or label or stem, _FIXED[kind]
        else:
            alone = {"point": "point", "marking": "mark", "value": "line"}.get(kind, "edge")
            stem = stem.removeprefix(f"{piece}_")
            what = named(label or stem, alone) if stem != "worked_out" else None
            what = what or _KINDS[kind]
        return self._piece(piece.replace("-", "_")) if piece else None, what

    def __call__(self, name, kind, stem, piece, label, inputs) -> dict:
        whole, what = self.of[name] = self._said(kind, stem, piece, label, inputs)
        en, es = (f"{p}: {w}" for p, w in zip(whole, what, strict=True)) if whole else (
            w[:1].upper() + w[1:] for w in what)
        count = self.used[en] = self.used.get(en, 0) + 1
        if count > 1:
            en, es = f"{en} {count}", f"{es} {count}"
        return {"en": en, "es": es}


__all__ = ["Labels", "named", "spoken"]
