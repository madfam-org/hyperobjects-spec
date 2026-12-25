from dataclasses import dataclass


@dataclass
class SeamCheck:
    side_a: list
    side_b: list
    tol_mm: float
    ease_mm: float


class PatternSet:
    def __init__(self, name, units="mm"):
        self.name, self.units = name, units
        self.pieces, self.seam_checks, self.bom, self.metadata = [], [], [], {}

    def add(self, piece):
        self.pieces.append(piece)
        return piece

    def piece(self, name):
        return next(p for p in self.pieces if p.name == name)

    def declare_seam(self, a, b, tol=1.5, ease=0.0):
        sides = [[side] if isinstance(side, tuple) else list(side) for side in (a, b)]
        self.seam_checks.append(SeamCheck(*sides, tol, ease))

    def verify(self):
        out = [{"level": "error", "kind": "degenerate_piece"}
               for p in self.pieces if p.area() < 100]
        for seam in self.seam_checks:
            a, b = (sum(self.piece(p).edge(e).length() for p, e in side)
                    for side in (seam.side_a, seam.side_b))
            if abs(a - b - seam.ease_mm) > seam.tol_mm:
                out.append({"level": "error", "kind": "seam_mismatch"})
        return out
