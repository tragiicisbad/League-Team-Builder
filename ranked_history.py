"""Evaluate dated Solo/Duo observations without assuming a provider's coverage."""

from calendar import monthrange
from dataclasses import dataclass
from datetime import date

from pcl_ratings import MASTER_TIERS, STANDARD_RANKS


SOLO_DUO = "RANKED_SOLO_5x5"


@dataclass(frozen=True)
class Observation:
    day: date | None
    tier: str
    division: str | None = None
    lp: int | None = None
    queue: str = SOLO_DUO

    @property
    def label(self):
        return f"{self.tier} {self.lp} LP" if self.tier in MASTER_TIERS else f"{self.tier} {self.division}"

    @property
    def order(self):
        if self.tier in MASTER_TIERS:
            if type(self.lp) is int and self.lp >= 0 and self.division is None:
                return len(STANDARD_RANKS), self.lp
        elif self.label in STANDARD_RANKS:
            return STANDARD_RANKS.index(self.label), 0
        return None


@dataclass(frozen=True)
class HistoryReport:
    source: str
    observations: tuple[Observation, ...] = ()
    current: Observation | None = None
    coverage: tuple[date, date] | None = None
    identity_resolved: bool = False
    complete: bool = False
    unavailable: bool = False


@dataclass(frozen=True)
class PeakEvidence:
    status: str
    start: date
    end: date
    peak: Observation | None = None
    source: str | None = None
    current: Observation | None = None


def evaluate_peak(as_of, reports):
    year = as_of.year - 1
    start = as_of.replace(year=year, day=min(as_of.day, monthrange(year, as_of.month)[1]))
    available = [report for report in reports if not report.unavailable]
    if not available:
        return PeakEvidence("External provider unavailable", start, as_of)
    resolved = [report for report in available if report.identity_resolved]
    if not resolved:
        return PeakEvidence("Account identity unresolved", start, as_of)

    dated = []
    complete_peaks = []
    complete_empty = False
    current = None
    for report in resolved:
        if (report.current and report.current.queue == SOLO_DUO and report.current.order is not None
                and type(report.current.day) is date and report.current.day <= as_of
                and (current is None or report.current.day > current.day)):
            current = report.current
        solo = [row for row in report.observations if row.queue == SOLO_DUO]
        valid = [row for row in solo if type(row.day) is date and row.order is not None]
        window = [row for row in valid if start <= row.day <= as_of]
        dated.extend((row, report.source) for row in window)
        if (report.complete and report.coverage and report.coverage[0] <= start
                and report.coverage[1] >= as_of and len(valid) == len(solo)):
            if window:
                complete_peaks.append((max(window, key=lambda row: (row.order, row.day)), report.source))
            else:
                complete_empty = True

    if len({row.tier for row, _ in dated if row.tier in MASTER_TIERS}) > 1:
        return PeakEvidence("Manual review required for mixed Master+ tiers", start, as_of, current=current)
    if not dated:
        status = ("No qualifying Solo/Duo history" if complete_empty else
                  "Current rank available only" if current else "Partial historical coverage")
        return PeakEvidence(status, start, as_of, current=current)
    peak, source = max(dated, key=lambda observed: (observed[0].order, observed[0].day))
    if complete_empty or any(row.order != peak.order for row, _ in complete_peaks):
        status = "Conflicting historical evidence"
    elif complete_peaks:
        status = "Historical peak confirmed"
        # Attribute a confirmed result to a complete report, including its date.
        peak, source = max(complete_peaks, key=lambda observed: observed[0].day)
    else:
        status = "Partial historical coverage"
    return PeakEvidence(status, start, as_of, peak, source, current)


def simulated_history(scenario):
    """Fixed fictional fixtures. This function is used only inside a test preview."""
    end = date(2026, 12, 14)
    if scenario == "providerdown":
        return evaluate_peak(end, (HistoryReport("Sandbox fixture", unavailable=True),))
    peak = Observation(date(2026, 3, 14), "Platinum", "I")
    current = Observation(end, "Gold", "II")
    if scenario == "decay":
        current = Observation(end, "Silver", "I")
    elif scenario == "master":
        peak = Observation(peak.day, "Master", lp=401)
        current = Observation(end, "Master", lp=200)
    coverage = (date(2026, 1, 1) if scenario == "partial" else date(2025, 12, 14), end)
    report = HistoryReport("Sandbox fixture", (peak, current), current, coverage, True, scenario != "partial")
    return evaluate_peak(end, (report,))
