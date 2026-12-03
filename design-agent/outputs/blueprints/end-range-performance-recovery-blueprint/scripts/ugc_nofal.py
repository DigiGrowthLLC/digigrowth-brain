"""fal.ai was out of credit (2026-12-02): build the two AI UGCs from approved footage only.
ugc-thursday   = generic first line + Kara's review card + offer end card (no city line, no $175 line)
ugc-square-one = generic first line + cached "first visit's 49 bucks, only 10 spots" take (ai_ads_work/takes/sq-t3.mp4 =
                 design-agent/references/default-ads/takes/sq-offer.mp4) + Daniel's review + end card
Once fal has credit, run default_ai_ads.py blueprint.json --generate for the full versions (keep sq-t3.mp4 in place)."""
import pathlib, sys
REPO = pathlib.Path(r"C:/Users/dylan/Videos/Business/AI Agents/DigiGrowth-Brain")
sys.path.insert(0, str(REPO / "design-agent/tools"))
import default_ai_ads as da
da.ACTORS["ugc-thursday"]["takes"] = []
sq = da.ACTORS["ugc-square-one"]
sq["takes"] = [t for t in sq["takes"] if t[0] == "sq-t3"]
b = da.Builder(pathlib.Path(__file__).resolve().parent.parent / "blueprint.json", False)
for n in da.ACTORS:
    b.ugc(n)
