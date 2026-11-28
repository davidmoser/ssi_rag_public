"""Regex extraction of statutory citations (DE/FR/IT), e.g. "Art. 23 lit. a BVG",
"art. 23 al. 1 let. a LPP", "art. 4 cpv. 1 LAI", "Art. 4 Abs. 1 IVG i.V.m. Art. 8 ATSG".

Shared by the Fedlex parser (cross-references inside acts) and later the case-law parser.
A citation without a recognised act abbreviation is returned with act=None (same act).
"""
import re

# Abbreviation -> SR number. DE / FR / IT forms; FR and IT share most abbreviations.
ACTS = {
    "BV": "101", "Cst.": "101", "Cost.": "101",
    "ATSG": "830.1", "LPGA": "830.1",
    "ATSV": "830.11", "OPGA": "830.11",
    "AHVG": "831.10", "LAVS": "831.10",
    "AHVV": "831.101", "RAVS": "831.101", "OAVS": "831.101",
    "IVG": "831.20", "LAI": "831.20",
    "IVV": "831.201", "RAI": "831.201", "OAI": "831.201",
    "ELG": "831.30", "LPC": "831.30",
    "ELV": "831.301", "OPC": "831.301", "OPC-AVS/AI": "831.301",
    "BVG": "831.40", "LPP": "831.40",
    "BVV 1": "831.435.1", "OPP 1": "831.435.1",
    "BVV 2": "831.441.1", "OPP 2": "831.441.1",
    "BVV 3": "831.461.3", "OPP 3": "831.461.3",
    "WEFV": "831.411", "OEPL": "831.411", "OPPA": "831.411",
    "FZG": "831.42", "LFLP": "831.42",
    "FZV": "831.425", "OLP": "831.425",
    "UVG": "832.20", "LAA": "832.20",
    "UVV": "832.202", "OLAA": "832.202",
    "ZGB": "210", "CC": "210",
    "OR": "220", "CO": "220",
    "DBG": "642.11", "LIFD": "642.11",
    "StHG": "642.14", "LHID": "642.14",
    "FZA": "0.142.112.681", "ALCP": "0.142.112.681",
    # additions 2026-10-15; FR/IT short titles from Fedlex (jolux:titleShort)
    "VFV": "831.111", "OAF": "831.111",
    "RV-AHV": "831.131.12", "OR-AVS": "831.131.12",
    "HVA": "831.135.1", "OMAV": "831.135.1",
    "HVI": "831.232.51", "OMAI": "831.232.51",
    "ASV": "831.403.2", "OFP": "831.403.2", "OFond": "831.403.2",
    "SFV": "831.432.1", "OFG": "831.432.1",
    "MVG": "833.1", "LAM": "833.1",
    "ÜLG": "837.2", "LPtra": "837.2", "LPTD": "837.2",
    "ÜLV": "837.21", "OPtra": "837.21", "OPTD": "837.21",
    # additions 2026-11-10 (phase 3 corpus)
    "AVIG": "837.0", "LACI": "837.0", "LADI": "837.0",
    "AVIV": "837.02", "OACI": "837.02", "OADI": "837.02",
    "EOG": "834.1", "LAPG": "834.1", "LIPG": "834.1",
    "EOV": "834.11", "RAPG": "834.11", "OAPG": "834.11", "OIPG": "834.11",
    "FamZG": "836.2", "LAFam": "836.2", "LAFami": "836.2",
    "FamZV": "836.21", "OAFam": "836.21", "OAFami": "836.21",
    "FLG": "836.1", "LFA": "836.1", "LAF": "836.1",
    "FLV": "836.11", "OFA": "836.11",
    "MVV": "833.11", "OAM": "833.11",
    "VVG": "221.229.1", "LCA": "221.229.1",
    "KVG": "832.10", "LAMal": "832.10",
    "KVV": "832.102", "OAMal": "832.102",
    "GgV": "831.232.21", "OIC": "831.232.21",
    "GgV-EDI": "831.232.211", "OIC-DFI": "831.232.211",
}

_ACT_ALT = "|".join(sorted((re.escape(a).replace(r"\ ", r"\s?") for a in ACTS), key=len, reverse=True))
_SUFFIX = r"(?:bis|ter|quater|quinquies|sexies|septies|octies|novies|decies)"
_NUM = r"\d+(?:\s?" + _SUFFIX + r"|[a-z](?![a-z]))?"
_SUB = (
    r"(?:\s*,?\s*(?P<{n}>(?:Abs\.|Absatz|al\.|alinéa|cpv\.|capoverso|para\.))\s*(?P<para{i}>\d+(?:\s?" + _SUFFIX + r"|[a-z](?![a-z]))?))?"
    r"(?:\s*,?\s*(?:Satz|phrase|per\.|frase)\s*\d+)?"
    r"(?:\s*,?\s*(?:lit\.|Bst\.|let\.|lett\.)\s*(?P<lit{i}>[a-z](?:bis|ter|quater)?))?"
    r"(?:\s*,?\s*(?:Ziff\.|ch\.|n\.|cifra)\s*(?P<num{i}>\d+))?"
)
CITATION = re.compile(
    r"\b(?P<kw>Art\.|Artikel|Artikels|art\.|article|articolo|artt?\.)\s*(?P<art>" + _NUM + r")"
    + _SUB.format(n="pk", i="")
    + r"(?:\s+(?P<ff>ff\.|ss\.|segg\.))?"
    + r"(?:\s+(?:des|der|de\s+la|du|de\s+l'|della|del|dell'|dello)?\s*(?P<act>" + _ACT_ALT + r")(?![\w-]))?"
)


def find_citations(text: str) -> list[dict]:
    out = []
    for m in CITATION.finditer(text):
        act = m.group("act")
        act_key = re.sub(r"\s+", " ", act) if act else None
        if act_key and act_key not in ACTS:  # "BVV2" -> "BVV 2"
            act_key = re.sub(r"(\D)(\d)$", r"\1 \2", act_key)
        out.append({
            "raw": m.group(0),
            "art": re.sub(r"\s+", "", m.group("art")),
            "para": m.group("para"),
            "lit": m.group("lit"),
            "num": m.group("num"),
            "ff": bool(m.group("ff")),
            "act": act_key,
            "sr": ACTS.get(act_key) if act_key else None,
            "offset": m.start(),
        })
    return out


if __name__ == "__main__":
    for s in [
        "gemäss Art. 23 lit. a BVG und Art. 4 Abs. 1 IVG i.V.m. Art. 8 ATSG",
        "selon l'art. 23 al. 1 let. a LPP et l'art. 16 LPGA",
        "ai sensi dell'art. 4 cpv. 1 LAI",
        "nach Artikel 34a Absatz 2 sowie Art. 15 Abs. 2bis",
        "Art. 5 Abs. 2 BVV 2; Art. 7 BVV2",
    ]:
        print(s)
        for c in find_citations(s):
            print("   ", {k: v for k, v in c.items() if v not in (None, False)})
