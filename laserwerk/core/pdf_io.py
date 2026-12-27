"""One PDF page in millimetres. Paths, nested forms and embedded images, no script execution."""
import base64
import io
import math

from .document import Document, PALETTE, Shape
from .formats import PT, _nearest

IDENTITY = (1, 0, 0, 1, 0, 0)


def _point(matrix, x, y):
    a, b, c, d, e, f = matrix
    return (a*x + c*y + e, b*x + d*y + f)


def _compose(m, n):
    a, b, c, d, _, _ = m
    x, y, z, w, u, v = map(float, n)
    return (a*x+c*y, b*x+d*y, a*z+c*w, b*z+d*w, *_point(m, u, v))


def read_page(path, page=0):
    from pypdf import PdfReader
    from pypdf.generic import ContentStream
    from ..gui.texts import t

    reader = PdfReader(path)
    count = len(reader.pages)
    if not count:
        raise ValueError(t("pdf.empty"))
    index = min(max(0, page), count-1)
    pg = reader.pages[index]
    if pg.rotation:
        from pypdf import PdfWriter
        writer = PdfWriter()
        pg = writer.add_page(pg)
        pg.transfer_rotation_to_content()
    unit = float(pg.user_unit) * PT
    box = pg.cropbox
    matrix = (unit, 0, 0, unit, -float(box.left)*unit, -float(box.bottom)*unit)
    doc = Document()
    notes = set()
    budget = 500000

    def parse(stream, resources, m, stroke, fill, ancestors=(), ancestors_names=()):
        nonlocal budget
        stack, subs = [], []
        current = None
        for args, op in stream.operations:
            budget -= 1
            if budget < 0:
                raise ValueError(t("pdf.partial"))
            if op == b"q":
                stack.append((m, stroke, fill))
            elif op == b"Q" and stack:
                m, stroke, fill = stack.pop()
            elif op == b"cm":
                m = _compose(m, args)
            elif op in (b"RG", b"rg", b"G", b"g", b"K", b"k", b"SC", b"sc", b"SCN", b"scn"):
                if not all(isinstance(v, (int, float)) for v in args):
                    notes.add("pdf.partial")
                    continue
                rgb = list(map(float, args))
                if len(rgb) == 1:
                    rgb *= 3
                if len(rgb) == 4:
                    rgb = [(1-v)*(1-rgb[3]) for v in rgb[:3]]
                if len(rgb) == 3:
                    if op.isupper():
                        stroke = rgb
                    else:
                        fill = rgb
            elif op in (b"m", b"re"):
                x, y = map(float, args[:2])
                current = _point(m, x, y)
                part = dict(start=list(current), segs=[], closed=False)
                subs.append(part)
                if op == b"re":
                    w, h = map(float, args[2:])
                    part["closed"] = True
                    part["segs"] = [["L", *_point(m, u, v)] for u, v in
                                    ((x+w, y), (x+w, y+h), (x, y+h), (x, y))]
            elif op in (b"l", b"c", b"v", b"y") and current is not None:
                pts = [_point(m, float(x), float(y)) for x, y in zip(args[::2], args[1::2])]
                if op == b"v":
                    pts.insert(0, current)
                if op == b"y":
                    pts.append(pts[-1])
                current = pts[-1]
                subs[-1]["segs"].append(["L" if op == b"l" else "C", *sum(pts, ())])
            elif op == b"h" and subs:
                subs[-1]["closed"] = True
                current = subs[-1]["start"]
            elif op in (b"S", b"s", b"B", b"b", b"B*", b"b*", b"f", b"F", b"f*", b"n"):
                paths = [s for s in subs if s["segs"]]
                if op != b"n" and paths:
                    filled = op in (b"f", b"F", b"f*")
                    for part in paths:
                        if filled or math.dist(part["start"], part["segs"][-1][-2:]) < 1e-6:
                            part["closed"] = True
                    if op in (b"s", b"b", b"b*"):
                        paths[-1]["closed"] = True
                    doc.add(Shape("path", _nearest(fill if filled else stroke), IDENTITY, {"subpaths": paths}))
                subs, current = [], None
            elif op == b"Do":
                name = args[0]
                obj = resources["/XObject"][name]
                if obj.get("/Subtype") == "/Form" and id(obj) not in ancestors and len(ancestors) < 20:
                    parse(ContentStream(obj, reader), obj.get("/Resources", resources).get_object(),
                          _compose(m, obj.get("/Matrix", IDENTITY)), stroke, fill, ancestors + (id(obj),), ancestors_names + (name,))
                elif obj.get("/Subtype") == "/Image":
                    try:
                        pic = pg.images[list(ancestors_names) + [name]].image
                        buf = io.BytesIO()
                        pic.save(buf, "PNG")
                        a, b, c, d, _, _ = m
                        w, h = math.hypot(a, b), math.hypot(c, d)
                        xf = (a/w, b/w, c/h, d/h, *_point(m, .5, .5))
                        doc.add(Shape("bitmap", 0, xf, dict(data=base64.b64encode(buf.getvalue()).decode(),
                                  w=w, h=h, file="", px_w=pic.width, px_h=pic.height)))
                    except (KeyError, ValueError, OSError, ZeroDivisionError, TypeError, AttributeError):
                        notes.add("pdf.partial")
                else:
                    notes.add("pdf.partial")
            elif op in (b"Tj", b"TJ", b"'", b'"'):
                notes.add("pdf.text")
            elif op in (b"W", b"W*", b"sh", b"INLINE IMAGE"):
                notes.add("pdf.partial")

    content = pg.get_contents()
    if content is not None:
        parse(content, pg["/Resources"] if "/Resources" in pg else {}, matrix, None, None)
    doc.import_notes = [t(key) for key in sorted(notes)]
    if count > 1:
        doc.import_notes.append(t("pdf.page", page=index+1, total=count))
    return doc


def write_page(doc, path):
    from PIL import Image
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject
    from .export import shape_subpaths

    writer = PdfWriter()
    page = writer.add_blank_page(width=doc.width/PT, height=doc.height/PT)
    images = DictionaryObject()
    page["/Resources"][NameObject("/XObject")] = images
    lines = [f"{0.1/PT:.7f} w"]
    for s in doc.shapes:
        if s.kind == "bitmap":
            if not s.params.get("data"):
                continue
            with Image.open(io.BytesIO(base64.b64decode(s.params["data"]))) as orig:
                im = orig.convert("RGBA")
                bg = Image.new("RGB", im.size, "white")
                bg.paste(im, mask=im.getchannel("A"))
            obj = DecodedStreamObject()
            obj.set_data(bg.tobytes())
            obj = obj.flate_encode()
            for k, v in (("/Type", "/XObject"), ("/Subtype", "/Image"), ("/ColorSpace", "/DeviceRGB"),
                         ("/Width", bg.width), ("/Height", bg.height), ("/BitsPerComponent", 8)):
                obj[NameObject(k)] = NameObject(v) if isinstance(v, str) else NumberObject(v)
            name = NameObject(f"/Im{len(images)}")
            images[name] = writer._add_object(obj)
            w, h = s.params["w"], s.params["h"]
            mat = _compose(s.xform, (w, 0, 0, h, -w/2, -h/2))
            lines.append("q " + " ".join(f"{n/PT:.8f}" for n in mat) + f" cm {name} Do Q")
            continue
        colour = PALETTE[s.layer % len(PALETTE)].lstrip("#")
        lines.append(" ".join(f"{int(colour[k:k+2],16)/255:.7f}" for k in (0, 2, 4)) + " RG")
        for sp in shape_subpaths(s, world=True):
            lines.append(" ".join(f"{n/PT:.8f}" for n in sp["start"]) + " m")
            for seg in sp["segs"]:
                lines.append(" ".join(f"{n/PT:.8f}" for n in seg[1:]) + (" l" if seg[0]=="L" else " c"))
            lines.append("s" if sp.get("closed") else "S")
    stream = DecodedStreamObject()
    stream.set_data("\n".join(lines).encode("ascii"))
    page[NameObject("/Contents")] = writer._add_object(stream)
    writer.write(path)
