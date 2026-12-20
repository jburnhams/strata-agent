"""The fonts a diagram's labels are drawn in, so a picture matches the app it goes into.

The renderer never uses system fonts (`strata_python.svg.render`), so a label draws only in a font file it is given. The
apps' own faces come from `@fontsource-variable` packages, which ship woff2: resvg cannot read that, so the same
families are bundled here as TrueType files (SIL OFL, licences beside them), taken from the Google Fonts release of each:

- **Instrument Sans**, flashtap's `--font-sans` (`web/src/styles/theme.css`): the default, since lessons are the first user;
- **Geist**, strata-react's own default (`--font-sans` in `strata.bare.css`), for anything else built on strata-react.

Both are variable fonts; resvg draws the default instance (regular weight), which is the weight a label wants."""

from pathlib import Path

HERE = Path(__file__).parent / "fonts"
DEFAULT_FAMILY = "Instrument Sans"
BUNDLED: dict[str, Path] = {
    "Instrument Sans": HERE / "InstrumentSans.ttf",
    "Geist": HERE / "Geist.ttf",
}


def font_files_for(family: str, given: list[str] | None, configured: str = "") -> list[str]:
    """The font files a run renders with: the ones asked for, else the configured one (`diagram_font`), else the bundled
    file for the brief's family, else none (and a brief with labels is then refused)."""
    if given:
        return list(given)
    if configured:
        return [configured]
    bundled = BUNDLED.get(family)
    return [str(bundled)] if bundled is not None else []
