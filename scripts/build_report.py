from __future__ import annotations

import csv
import json
from pathlib import Path

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "reports" / "results"
FIGURES = ROOT / "reports" / "figures"
FINAL = ROOT / "reports" / "final"
OUTPUT = FINAL / "MMF1927_Sector_Rotation_Report.docx"

BLUE = "2E74B5"
DARK_BLUE = "1F4D78"
NAVY = "0B2545"
GRAY = "5F6B7A"
LIGHT_GRAY = "F2F4F7"
CALLOUT = "F4F6F9"
RED = "9B1C1C"
GOLD = "7A5A00"
TABLE_WIDTH_DXA = 9360
TABLE_INDENT_DXA = 120


def set_font(
    run,
    *,
    name: str = "Calibri",
    size: float | None = None,
    color: str | None = None,
    bold: bool | None = None,
    italic: bool | None = None,
) -> None:
    run.font.name = name
    run._element.get_or_add_rPr().rFonts.set(qn("w:ascii"), name)
    run._element.get_or_add_rPr().rFonts.set(qn("w:hAnsi"), name)
    if size is not None:
        run.font.size = Pt(size)
    if color is not None:
        run.font.color.rgb = RGBColor.from_string(color)
    if bold is not None:
        run.bold = bold
    if italic is not None:
        run.italic = italic


def set_cell_shading(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shading = tc_pr.find(qn("w:shd"))
    if shading is None:
        shading = OxmlElement("w:shd")
        tc_pr.append(shading)
    shading.set(qn("w:fill"), fill)


def set_cell_margins(cell) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_mar = tc_pr.find(qn("w:tcMar"))
    if tc_mar is None:
        tc_mar = OxmlElement("w:tcMar")
        tc_pr.append(tc_mar)
    for edge, value in (
        ("top", 80),
        ("start", 120),
        ("bottom", 80),
        ("end", 120),
    ):
        node = tc_mar.find(qn(f"w:{edge}"))
        if node is None:
            node = OxmlElement(f"w:{edge}")
            tc_mar.append(node)
        node.set(qn("w:w"), str(value))
        node.set(qn("w:type"), "dxa")


def set_table_geometry(table, widths_dxa: list[int]) -> None:
    if sum(widths_dxa) != TABLE_WIDTH_DXA:
        raise ValueError("Table widths must sum to 9360 DXA")
    table.alignment = WD_TABLE_ALIGNMENT.LEFT
    table.autofit = False
    tbl_pr = table._tbl.tblPr
    for tag in ("w:tblW", "w:tblInd", "w:tblLayout"):
        existing = tbl_pr.find(qn(tag))
        if existing is not None:
            tbl_pr.remove(existing)
    tbl_w = OxmlElement("w:tblW")
    tbl_w.set(qn("w:w"), str(TABLE_WIDTH_DXA))
    tbl_w.set(qn("w:type"), "dxa")
    tbl_pr.append(tbl_w)
    tbl_ind = OxmlElement("w:tblInd")
    tbl_ind.set(qn("w:w"), str(TABLE_INDENT_DXA))
    tbl_ind.set(qn("w:type"), "dxa")
    tbl_pr.append(tbl_ind)
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    tbl_pr.append(layout)

    grid = table._tbl.tblGrid
    for child in list(grid):
        grid.remove(child)
    for width in widths_dxa:
        grid_col = OxmlElement("w:gridCol")
        grid_col.set(qn("w:w"), str(width))
        grid.append(grid_col)
    for row in table.rows:
        for index, cell in enumerate(row.cells):
            tc_pr = cell._tc.get_or_add_tcPr()
            tc_w = tc_pr.find(qn("w:tcW"))
            if tc_w is None:
                tc_w = OxmlElement("w:tcW")
                tc_pr.append(tc_w)
            tc_w.set(qn("w:w"), str(widths_dxa[index]))
            tc_w.set(qn("w:type"), "dxa")
            cell.width = Inches(widths_dxa[index] / 1440)
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            set_cell_margins(cell)


def add_page_field(paragraph) -> None:
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = " PAGE "
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    text = OxmlElement("w:t")
    text.text = "1"
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.extend([begin, instr, separate, text, end])
    set_font(run, size=9, color=GRAY)


def configure_styles(doc: Document) -> None:
    section = doc.sections[0]
    section.page_width = Inches(8.5)
    section.page_height = Inches(11)
    section.top_margin = Inches(1)
    section.right_margin = Inches(1)
    section.bottom_margin = Inches(1)
    section.left_margin = Inches(1)
    section.header_distance = Inches(0.492)
    section.footer_distance = Inches(0.492)

    styles = doc.styles
    normal = styles["Normal"]
    normal.font.name = "Calibri"
    normal._element.rPr.rFonts.set(qn("w:ascii"), "Calibri")
    normal._element.rPr.rFonts.set(qn("w:hAnsi"), "Calibri")
    normal.font.size = Pt(11)
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.line_spacing = 1.10

    for style_name, size, color, before, after in (
        ("Heading 1", 16, BLUE, 16, 8),
        ("Heading 2", 13, BLUE, 12, 6),
        ("Heading 3", 12, DARK_BLUE, 8, 4),
    ):
        style = styles[style_name]
        style.font.name = "Calibri"
        style._element.rPr.rFonts.set(qn("w:ascii"), "Calibri")
        style._element.rPr.rFonts.set(qn("w:hAnsi"), "Calibri")
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = RGBColor.from_string(color)
        style.paragraph_format.space_before = Pt(before)
        style.paragraph_format.space_after = Pt(after)
        style.paragraph_format.keep_with_next = True

    for style_name in ("List Bullet", "List Number"):
        style = styles[style_name]
        style.font.name = "Calibri"
        style.font.size = Pt(11)
        style.paragraph_format.left_indent = Inches(0.5)
        style.paragraph_format.first_line_indent = Inches(-0.25)
        style.paragraph_format.space_after = Pt(8)
        style.paragraph_format.line_spacing = 1.167


def configure_header_footer(doc: Document) -> None:
    section = doc.sections[0]
    header = section.header
    p = header.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p.paragraph_format.space_after = Pt(0)
    run = p.add_run("MMF1927  |  Sector Rotation Research")
    set_font(run, size=8.5, color=GRAY, bold=True)

    footer = section.footer
    p = footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    p.paragraph_format.space_before = Pt(0)
    run = p.add_run("MMF1927  |  ")
    set_font(run, size=9, color=GRAY)
    add_page_field(p)


def add_cover(doc: Document) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(80)
    p.paragraph_format.space_after = Pt(18)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("RESEARCH REPORT")
    set_font(run, size=11, color=GOLD, bold=True)

    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(10)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("Can Macro Regimes Improve\nSector Rotation?")
    set_font(run, size=28, color=NAVY, bold=True)

    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(32)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(
        "Leakage-safe forecasts and a net-of-cost portfolio across 11 sector ETFs"
    )
    set_font(run, size=14, color=DARK_BLUE)

    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(92)
    p.paragraph_format.space_after = Pt(8)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("Member 1  |  Member 2  |  Member 3  |  Member 4")
    set_font(run, size=11.5, color=NAVY, bold=True)

    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(4)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("Course-registration names must replace placeholders")
    set_font(run, size=9.5, color=RED, italic=True)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("MMF1927H Workshop in Mathematical Finance  |  July 2026")
    set_font(run, size=10, color=GRAY)
    doc.add_page_break()


def add_heading(doc: Document, text: str, level: int = 1) -> None:
    doc.add_heading(text, level=level)


def add_bullet(doc: Document, text: str) -> None:
    p = doc.add_paragraph(style="List Bullet")
    p.add_run(text)


def add_callout(
    doc: Document,
    label: str,
    text: str,
    *,
    color: str = NAVY,
) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(10)
    p.paragraph_format.left_indent = Inches(0.12)
    p.paragraph_format.right_indent = Inches(0.12)
    p.paragraph_format.line_spacing = 1.1
    p_pr = p._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), CALLOUT)
    p_pr.append(shd)
    run = p.add_run(f"{label}: ")
    set_font(run, size=11, color=color, bold=True)
    run = p.add_run(text)
    set_font(run, size=11, color="000000")


def add_table(
    doc: Document,
    headers: list[str],
    rows: list[list[str]],
    widths_dxa: list[int],
    *,
    font_size: float = 9.5,
) -> None:
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    set_table_geometry(table, widths_dxa)
    header = table.rows[0]
    tr_pr = header._tr.get_or_add_trPr()
    repeat = OxmlElement("w:tblHeader")
    repeat.set(qn("w:val"), "true")
    tr_pr.append(repeat)
    for index, value in enumerate(headers):
        cell = header.cells[index]
        set_cell_shading(cell, LIGHT_GRAY)
        p = cell.paragraphs[0]
        p.paragraph_format.space_after = Pt(0)
        run = p.add_run(value)
        set_font(run, size=font_size, color=NAVY, bold=True)
    for values in rows:
        row = table.add_row()
        for index, value in enumerate(values):
            p = row.cells[index].paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            run = p.add_run(value)
            set_font(run, size=font_size)
    set_table_geometry(table, widths_dxa)
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(4)


def add_figure(
    doc: Document,
    filename: str,
    caption: str,
    *,
    width: float = 6.3,
) -> None:
    path = FIGURES / filename
    p = doc.add_paragraph()
    p.paragraph_format.keep_with_next = True
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(3)
    run = p.add_run()
    run.add_picture(str(path), width=Inches(width))
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(8)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(caption)
    set_font(run, size=9, color=GRAY, italic=True)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def pct(value: str, digits: int = 1) -> str:
    return f"{100 * float(value):.{digits}f}%"


def num(value: str, digits: int = 3) -> str:
    return f"{float(value):.{digits}f}"


def build() -> Path:
    headline = json.loads(
        (RESULTS / "headline_summary.json").read_text(encoding="utf-8")
    )
    sample = json.loads(
        (RESULTS / "sample_summary.json").read_text(encoding="utf-8")
    )
    residual = json.loads(
        (RESULTS / "residual_interpretation.json").read_text(encoding="utf-8")
    )
    signal = read_csv(RESULTS / "signal_metrics.csv")
    portfolio = read_csv(RESULTS / "portfolio_metrics.csv")
    folds = read_csv(RESULTS / "fold_manifest.csv")
    features = read_csv(RESULTS / "feature_manifest.csv")

    holdout_signal = {
        row["model"]: row
        for row in signal
        if row["fold"] == "holdout_2025_2026"
    }
    holdout_portfolio = {
        row["model"]: row
        for row in portfolio
        if row["segment"] == "holdout"
        and row["return_series"] == "net_return_5bps"
    }

    FINAL.mkdir(parents=True, exist_ok=True)
    doc = Document()
    configure_styles(doc)
    configure_header_footer(doc)
    add_cover(doc)

    add_heading(doc, "Executive summary")
    add_callout(
        doc,
        "Answer",
        (
            "The macro extension is not supported. It wins only "
            f"{headline['macro_development_fold_wins']} of "
            f"{headline['macro_development_folds']} development folds and "
            "underperforms price-only Elastic Net on the untouched holdout."
        ),
        color=RED,
    )
    doc.add_paragraph(
        "We test whether market-observable macro and financial-condition "
        "signals improve 21-trading-day SPY-relative forecasts across the "
        "11 Select Sector SPDR ETFs beyond price information alone. The "
        "pipeline uses point-in-time macro releases, next-open execution, "
        "date-grouped purged validation, and a non-overlapping long-short "
        "portfolio after transaction costs."
    )
    add_table(
        doc,
        ["Holdout model", "Rank IC", "Net return", "Net Sharpe", "Max DD"],
        [
            [
                "Price-only Elastic Net",
                num(holdout_signal["elastic_price"]["mean_rank_ic"]),
                pct(holdout_portfolio["elastic_price"]["annualized_return"]),
                num(holdout_portfolio["elastic_price"]["sharpe"]),
                pct(holdout_portfolio["elastic_price"]["maximum_drawdown"]),
            ],
            [
                "Macro Elastic Net",
                num(holdout_signal["elastic_macro"]["mean_rank_ic"]),
                pct(holdout_portfolio["elastic_macro"]["annualized_return"]),
                num(holdout_portfolio["elastic_macro"]["sharpe"]),
                pct(holdout_portfolio["elastic_macro"]["maximum_drawdown"]),
            ],
        ],
        [2800, 1400, 1700, 1700, 1760],
    )
    add_bullet(
        doc,
        "Development evidence is unstable: macro beats price-only in only "
        "two of four outer folds.",
    )
    add_bullet(
        doc,
        "The primary macro portfolio is slightly positive at 5 bps, but its "
        "holdout Sharpe is only 0.063 and it fails the incremental-value test.",
    )
    add_bullet(
        doc,
        "A strong negative result is still useful: it narrows the next test "
        "toward more stable sector exposures or a longer macro history.",
    )

    add_heading(doc, "1. Research design")
    doc.add_paragraph(
        "The strategy is framed as sector and factor timing rather than "
        "stock-specific alpha. A signal is formed after the close on date t, "
        "positions enter at the next open, and the label ends at the 21st "
        "close. Returns are measured relative to SPY."
    )
    add_table(
        doc,
        ["Component", "Accepted design"],
        [
            ["Universe", "11 Select Sector SPDR ETFs; dynamic inception history"],
            ["Target", "21-session next-open sector return minus SPY return"],
            [
                "Price history",
                f"{sample['price_ready_first_date']} to "
                f"{sample['price_ready_last_date']}",
            ],
            [
                "Fair macro window",
                f"{sample['macro_ready_first_date']} to "
                f"{sample['macro_ready_last_date']}",
            ],
            ["Final holdout", "2025-01-02 onward; evaluated once"],
            ["Selection", "Mean outer-fold rank IC; simpler model within 0.005"],
        ],
        [2100, 7260],
    )
    add_figure(
        doc,
        "sample_timeline.png",
        "Figure 1. Effective price and macro samples after causal readiness rules.",
    )

    add_heading(doc, "2. Data, cleaning, and causality")
    doc.add_paragraph(
        "ETF prices are stored in immutable snapshots. Macro observations use "
        "ALFRED initial releases and become available on the first SPY session "
        "strictly after the release date. A dated security master controls "
        "instrument identity and inception. Missing public macro vintages are "
        "left missing instead of being backfilled from revised history."
    )
    add_bullet(
        doc,
        "Point-in-time: release dates, conservative next-session availability, "
        "and maximum-staleness rules prevent revised or stale macro values from "
        "appearing early.",
    )
    add_bullet(
        doc,
        "Target timing: adjusted open on t+1 through adjusted close on t+21 "
        "prevents an unrealistic same-close fill.",
    )
    add_bullet(
        doc,
        "Small cross-section: ranks standardize features while raw values and "
        "review flags remain available for audit.",
    )
    add_callout(
        doc,
        "Limitation",
        "The common macro-ready window starts in March 2019, so the number of "
        "independent macro regimes is limited even though the panel has 11 rows "
        "per date.",
        color=GOLD,
    )

    add_heading(doc, "3. Features and economic rationale")
    doc.add_paragraph(
        "The accepted manifest contains 15 causal features. Internal price "
        "characteristics capture trend and risk. External macro variables "
        "measure rates, inflation, financial conditions, the dollar, oil, and "
        "simple regimes. Training-period absolute Spearman screening at 0.90 "
        "drops near duplicates; no candidate was removed in the accepted run."
    )
    price_features = [row for row in features if row["category"] == "internal"]
    add_table(
        doc,
        ["Family", "Retained features", "Economic role"],
        [
            [
                "Price",
                ", ".join(row["name"].replace("_rank", "") for row in price_features),
                "Trend persistence and recent risk",
            ],
            [
                "Macro",
                (
                    "Curve; 2y/10y, inflation, NFCI and funds-rate changes; "
                    "dollar/oil returns; two regimes"
                ),
                "Sector sensitivity to changing macro states",
            ],
        ],
        [1500, 5000, 2860],
        font_size=9,
    )
    add_callout(
        doc,
        "Paper-derived feature",
        "The 12-minus-1 momentum rank measures close(t-21) / close(t-252) - 1, "
        "skipping the most recent month following Jegadeesh and Titman (1993).",
    )
    add_callout(
        doc,
        "Cross-sectional identification",
        "A macro value repeated across every sector cannot alter same-date "
        "rankings in a pooled linear model. Sector indicators and sector-macro "
        "interactions create the needed cross-sectional variation.",
    )

    add_heading(doc, "4. Models and leakage-safe validation")
    doc.add_paragraph(
        "Four models are compared on the same eligible dates: six-month "
        "momentum, price-only Elastic Net, macro Elastic Net, and macro "
        "LightGBM. Elastic Net tests 12 alpha/l1 combinations; LightGBM tests "
        "three constrained tree settings. Inner-fold rank IC selects "
        "hyperparameters inside each outer training window."
    )
    fold_rows = [
        [
            row["fold"].replace("year_", "").replace(
                "holdout_2025_2026", "Holdout"
            ),
            row["train_end"],
            f"{row['test_start']} to {row['test_end']}",
            row["purge_trading_days"],
        ]
        for row in folds
    ]
    add_table(
        doc,
        ["Fold", "Train end", "Test window", "Purge"],
        fold_rows,
        [1200, 1800, 4600, 1760],
    )
    add_figure(
        doc,
        "cv_folds.png",
        "Figure 2. Expanding outer folds keep dates intact and insert a 21-session purge.",
    )

    doc.add_page_break()
    add_heading(doc, "5. Predictive evidence")
    dev_ic = headline["development_mean_rank_ic"]
    add_table(
        doc,
        ["Model", "Development mean rank IC", "Holdout rank IC", "Holdout hit"],
        [
            [
                "Macro Elastic Net",
                f"{dev_ic['elastic_macro']:.3f}",
                num(holdout_signal["elastic_macro"]["mean_rank_ic"]),
                pct(holdout_signal["elastic_macro"]["hit_rate"]),
            ],
            [
                "Macro LightGBM",
                f"{dev_ic['lightgbm_macro']:.3f}",
                num(holdout_signal["lightgbm_macro"]["mean_rank_ic"]),
                pct(holdout_signal["lightgbm_macro"]["hit_rate"]),
            ],
            [
                "Price-only Elastic Net",
                f"{dev_ic['elastic_price']:.3f}",
                num(holdout_signal["elastic_price"]["mean_rank_ic"]),
                pct(holdout_signal["elastic_price"]["hit_rate"]),
            ],
            [
                "Six-month momentum",
                f"{dev_ic['momentum_126d']:.3f}",
                num(holdout_signal["momentum_126d"]["mean_rank_ic"]),
                pct(holdout_signal["momentum_126d"]["hit_rate"]),
            ],
        ],
        [2650, 2450, 2000, 2260],
    )
    add_figure(
        doc,
        "model_ic_by_fold.png",
        "Figure 3. Rank IC changes sign across regimes; average differences are small.",
        width=5.8,
    )
    doc.add_paragraph(
        "Macro Elastic Net has the highest mean development IC, but its "
        "advantage is not stable. Price-only Elastic Net is materially stronger "
        "on the untouched holdout. HAC confidence intervals around holdout IC "
        "remain wide, reinforcing the need to emphasize fold stability and "
        "portfolio evidence rather than row counts."
    )

    add_heading(doc, "6. Portfolio implementation and results")
    doc.add_paragraph(
        "On non-overlapping 21-session rebalance dates, the strategy goes long "
        "the top three sectors and short the bottom three equally. Gross "
        "exposure is 100%, net dollar exposure is zero, and each position is "
        "capped at one sixth. Positions are marked daily through the 21st close."
    )
    add_table(
        doc,
        [
            "Model",
            "Net return",
            "Volatility",
            "Sharpe",
            "Max DD",
            "Turnover",
        ],
        [
            [
                "Price-only Elastic Net",
                pct(holdout_portfolio["elastic_price"]["annualized_return"]),
                pct(
                    holdout_portfolio["elastic_price"][
                        "annualized_volatility"
                    ]
                ),
                num(holdout_portfolio["elastic_price"]["sharpe"]),
                pct(holdout_portfolio["elastic_price"]["maximum_drawdown"]),
                num(holdout_portfolio["elastic_price"]["average_turnover"]),
            ],
            [
                "Macro Elastic Net",
                pct(holdout_portfolio["elastic_macro"]["annualized_return"]),
                pct(
                    holdout_portfolio["elastic_macro"][
                        "annualized_volatility"
                    ]
                ),
                num(holdout_portfolio["elastic_macro"]["sharpe"]),
                pct(holdout_portfolio["elastic_macro"]["maximum_drawdown"]),
                num(holdout_portfolio["elastic_macro"]["average_turnover"]),
            ],
            [
                "Macro LightGBM",
                pct(holdout_portfolio["lightgbm_macro"]["annualized_return"]),
                pct(
                    holdout_portfolio["lightgbm_macro"][
                        "annualized_volatility"
                    ]
                ),
                num(holdout_portfolio["lightgbm_macro"]["sharpe"]),
                pct(holdout_portfolio["lightgbm_macro"]["maximum_drawdown"]),
                num(holdout_portfolio["lightgbm_macro"]["average_turnover"]),
            ],
            [
                "Six-month momentum",
                pct(holdout_portfolio["momentum_126d"]["annualized_return"]),
                pct(
                    holdout_portfolio["momentum_126d"][
                        "annualized_volatility"
                    ]
                ),
                num(holdout_portfolio["momentum_126d"]["sharpe"]),
                pct(holdout_portfolio["momentum_126d"]["maximum_drawdown"]),
                num(holdout_portfolio["momentum_126d"]["average_turnover"]),
            ],
        ],
        [2450, 1450, 1450, 1250, 1350, 1410],
        font_size=8.7,
    )
    add_figure(
        doc,
        "cumulative_returns.png",
        "Figure 4. OOS net performance at 5 bps one-way cost.",
    )
    add_figure(
        doc,
        "cost_sensitivity.png",
        (
            "Figure 5. Cost sensitivity confirms that the primary macro "
            "holdout edge is economically thin."
        ),
    )
    add_callout(
        doc,
        "Risk check",
        "Macro Elastic Net's holdout SPY beta is 0.166, below the 0.20 trigger, "
        "so the trailing-126-day beta hedge is reported as robustness rather "
        "than activated in the primary result.",
    )

    doc.add_page_break()
    add_heading(doc, "7. Diagnostics, interpretation, and limitations")
    doc.add_paragraph(
        "Residual tests use only outer-fold and holdout predictions. Per-ETF "
        "Durbin-Watson and Ljung-Box results are complemented by pooled "
        "Breusch-Pagan, White, and Jarque-Bera tests. The diagnostic sample "
        "uses one date every 21 sessions inside each fold so overlapping "
        "labels do not create mechanical serial dependence."
    )
    pooled = read_csv(RESULTS / "residual_diagnostics_pooled.csv")
    add_table(
        doc,
        ["Test", "Statistic", "p-value", "Reading"],
        [
            [
                row["test"],
                num(row["statistic"], 2),
                f"{float(row['pvalue']):.3g}",
                (
                    "Reject"
                    if float(row["pvalue"]) < 0.05
                    else "Do not reject at 5%"
                ),
            ]
            for row in pooled
        ],
        [1900, 1800, 1800, 3860],
    )
    add_figure(
        doc,
        "residual_acf.png",
        "Figure 6. OOS residual autocorrelation for the selected macro model.",
    )
    add_callout(
        doc,
        "Classification",
        (
            f"{residual['classification'].capitalize()}. "
            f"{residual['decision']}"
        ),
        color=GOLD,
    )
    add_bullet(
        doc,
        "Short common sample: the fair macro comparison spans March 2019 to "
        "June 2026 and contains few independent regimes.",
    )
    add_bullet(
        doc,
        "Model instability: rank IC changes sign by fold and uncertainty is "
        "large even when point estimates are positive.",
    )
    add_bullet(
        doc,
        "Portfolio assumptions: equal-weight long-short construction and "
        "fixed bps costs are transparent but do not model market impact.",
    )
    add_bullet(
        doc,
        "Residual structure: post-hoc evidence is not converted into a second "
        "strategy without a new preregistration and untouched test.",
    )

    add_heading(doc, "8. Conclusion and next step")
    add_callout(
        doc,
        "Conclusion",
        "Observable macro regimes do not demonstrate stable incremental value "
        "over price-only Elastic Net for this one-month sector-rotation design.",
        color=RED,
    )
    doc.add_paragraph(
        "The evidence is useful precisely because the conclusion is constrained "
        "by the preregistered rule. Macro has a small development average, but "
        "not a majority of fold wins, and it loses the final holdout comparison "
        "on both prediction quality and net portfolio Sharpe."
    )
    add_bullet(
        doc,
        "With one additional week, preregister a longer-sample exposure design "
        "using stable sector sensitivities rather than date-repeated macro "
        "levels alone.",
    )
    add_bullet(
        doc,
        "Preserve the current holdout as spent; any residual or exposure idea "
        "requires a new future test period.",
    )
    add_bullet(
        doc,
        "Replace all four author placeholders and record an attributable commit "
        "and cross-review for each member before submission.",
    )

    add_heading(doc, "9. Reproducibility and ownership")
    doc.add_paragraph(
        "The accepted build is produced by one command. Its run manifest records "
        "the input panel hash, raw manifest, Git commit, modeling and backtest "
        "configuration, selected models, and SHA-256 hashes for every result "
        "table and figure."
    )
    p = doc.add_paragraph()
    p.style = doc.styles["Normal"]
    run = p.add_run(
        ".\\.venv\\Scripts\\python.exe scripts\\run_research.py "
        "--panel data\\processed\\analysis_panel_20260728T231348Z_3c132ad1f29e.parquet "
        "--manifest data\\raw\\manifests\\20260728T231348Z.json"
    )
    set_font(run, name="Consolas", size=8.5, color=NAVY)
    add_table(
        doc,
        ["Member", "Workstream", "Presentation"],
        [
            ["Member 1", "Data and reproducibility", "Slides 1-3, 0:00-3:00"],
            ["Member 2", "Features and research", "Slides 4-5, 3:00-6:00"],
            ["Member 3", "Modeling and validation", "Slides 6-7, 6:00-9:00"],
            [
                "Member 4",
                "Portfolio and interpretation",
                "Slides 8-10, 9:00-12:00",
            ],
        ],
        [1700, 4300, 3360],
    )

    add_heading(doc, "References")
    references = [
        (
            "Jegadeesh, N., and S. Titman (1993). Returns to Buying Winners "
            "and Selling Losers: Implications for Stock Market Efficiency. "
            "Journal of Finance 48(1), 65-91."
        ),
        "MMF1927H Day 3: Feature Engineering course slides.",
        "MMF1927H Day 4: Prediction, Portfolio, and Use Cases course slides.",
        "MMF1927H Day 5: Group Presentations course slides.",
        (
            "Federal Reserve Bank of St. Louis. FRED and ALFRED economic data; "
            "initial-release observations preserved in the project snapshot."
        ),
        (
            "Yahoo Finance chart endpoint. Adjusted OHLCV data used for "
            "educational research subject to Yahoo's terms."
        ),
    ]
    for reference in references:
        p = doc.add_paragraph(style="List Number")
        p.paragraph_format.space_after = Pt(3)
        p.paragraph_format.line_spacing = 1.0
        run = p.add_run(reference)
        set_font(run, size=9.5)

    doc.core_properties.title = (
        "Can Macro Regimes Improve Sector Rotation?"
    )
    doc.core_properties.subject = (
        "MMF1927 Day 3-5 sector rotation research report"
    )
    doc.core_properties.author = "Member 1; Member 2; Member 3; Member 4"
    doc.core_properties.keywords = (
        "sector rotation, Elastic Net, LightGBM, purged validation, portfolio"
    )
    doc.save(OUTPUT)
    return OUTPUT


if __name__ == "__main__":
    print(build())
