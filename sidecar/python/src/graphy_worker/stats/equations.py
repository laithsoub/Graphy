"""Model metadata shared with the desktop. Formulas are labels, never evaluated."""

import json
from dataclasses import dataclass
from importlib.resources import files

import numpy as np
from scipy import special

from ..errors import InvalidInputError


@dataclass(frozen=True)
class Equation:
    label: str
    group: str
    parameters: tuple[str, ...]
    formula: str
    positive: tuple[str, ...]
    nonnegative: bool
    logFormula: str | None
    aliases: tuple[str, ...]

    def names(self, scale: str) -> tuple[str, ...]:
        if scale == "log" and self.logFormula:
            return tuple("Log" + p if p in ("EC50", "IC50") else p for p in self.parameters)
        return self.parameters


def _catalog() -> dict[str, Equation]:
    data = json.loads(files(__package__).joinpath("equations.json").read_text("utf-8"))
    for entry in data.values():
        for key in ("parameters", "aliases", "positive"):
            entry[key] = tuple(entry[key])
    return {key: Equation(**value) for key, value in data.items()}


CATALOG = _catalog()
ALIASES = {alias: key for key, item in CATALOG.items() for alias in item.aliases}


def _association(x, p):
    return -p["Plateau"] * np.expm1(-p["K"] * x)


def _decay(x, p):
    plateau = p.get("Plateau", 0.0)
    return plateau + (p["Y0"] - plateau) * np.exp(-p["K"] * x)


def _binding(x, p):
    return p["Bmax"] * x / (p["Kd"] + x) + p.get("NS", 0.0) * x


def _gaussian(x, p):
    return p["Baseline"] + p["Amplitude"] * np.exp(
        -0.5 * ((x - p["Center"]) / p["Sigma"]) ** 2
    )


def _lorentzian(x, p):
    return p["Baseline"] + p["Amplitude"] / (1 + ((x - p["Center"]) / p["HWHM"]) ** 2)


def _hill(x, half, slope):
    """x^h / (half^h + x^h), without overflow and with the right limit at X = 0."""
    with np.errstate(divide="ignore", over="ignore"):
        z = slope * (np.log(x) - np.log(half))
    return np.where(x > 0, special.expit(np.clip(z, -700, 700)), 0.0 if slope > 0 else 1.0)


def _dose(x, p, name):
    """Half-response position on a linear or a log axis."""
    if "Log" + name in p:
        return special.expit(np.log(10.0) * (x - p["Log" + name]))
    return x / (p[name] + x)


def _normalized(x, p):
    if "LogEC50" in p:
        return 100 * special.expit(np.clip(np.log(10.0) * (x - p["LogEC50"]) * p["HillSlope"], -700, 700))
    return 100 * _hill(x, p["EC50"], p["HillSlope"])


def _site(x, k):
    return x / (k + x)


def _after(x, p, change):
    """Flat at Y0 until X0, then ``change`` of the time since."""
    return np.where(x < p["X0"], p["Y0"], change(np.maximum(x - p["X0"], 0.0)))


def _beta_growth(x, p):
    te, tm = p["Te"], p["Tm"]
    if tm >= te:
        return np.full_like(x, np.nan, dtype=float)
    return p["Ym"] * (1 + (te - x) / (te - tm)) * np.power(x / te, te / (te - tm))


def _segments(x, p):
    joint = p["Intercept1"] + p["Slope1"] * p["X0"]
    return np.where(x < p["X0"], p["Intercept1"] + p["Slope1"] * x, joint + p["Slope2"] * (x - p["X0"]))


def _polynomial(x, p):
    out = np.zeros_like(x, dtype=float)
    for name in sorted(p, reverse=True):
        out = out * x + p[name]
    return out


def _wave(x, p):
    return p["Amplitude"] * np.sin(2 * np.pi * x / p["Wavelength"] + p["PhaseShift"])


def _bump(x, a, c, s):
    return a * np.exp(-0.5 * ((x - c) / s) ** 2)


def _log_x(x):
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.log10(x)


CURVES = {
    "associationZero": _association,
    "onePhaseDecay": _decay,
    "decayZero": _decay,
    "oneSiteBinding": _binding,
    "oneSiteTotal": _binding,
    "gaussianPeak": _gaussian,
    "lorentzianPeak": _lorentzian,
    "quadratic": _polynomial,
    "threePL": lambda x, p: p["Bottom"] + (p["Top"] - p["Bottom"]) * _dose(x, p, "EC50"),
    "threePLInhibition": lambda x, p: p["Top"] - (p["Top"] - p["Bottom"]) * _dose(x, p, "IC50"),
    "normalizedResponse": _normalized,
    "biphasic": lambda x, p: p["Bottom"] + (p["Top"] - p["Bottom"]) * (
        p["Fraction"] * _site(x, p["EC50_1"]) + (1 - p["Fraction"]) * _site(x, p["EC50_2"])
    ),
    "bellShaped": lambda x, p: p["Base"] + p["Rise"] * _site(x, p["EC50_1"]) - p["Fall"] * _site(x, p["EC50_2"]),
    "oneSiteHill": lambda x, p: p["Bmax"] * _hill(x, p["Kd"], p["h"]),
    "twoSiteBinding": lambda x, p: p["BmaxHi"] * _site(x, p["KdHi"]) + p["BmaxLo"] * _site(x, p["KdLo"]),
    "nonspecificBinding": lambda x, p: p["NS"] * x + p["Background"],
    "allosteric": lambda x, p: p["Vmax"] * _hill(x, p["Khalf"], p["h"]),
    "substrateInhibition": lambda x, p: p["Vmax"] * x / (p["Km"] + x * (1 + x / p["Ki"])),
    "onePhaseAssociation": lambda x, p: p["Y0"] - (p["Plateau"] - p["Y0"]) * np.expm1(-p["K"] * x),
    "plateauDecay": lambda x, p: _after(x, p, lambda t: p["Plateau"] + (p["Y0"] - p["Plateau"]) * np.exp(-p["K"] * t)),
    "plateauAssociation": lambda x, p: _after(x, p, lambda t: p["Y0"] - (p["Plateau"] - p["Y0"]) * np.expm1(-p["K"] * t)),
    "twoPhaseDecay": lambda x, p: p["Plateau"] + p["SpanFast"] * np.exp(-p["KFast"] * x) + p["SpanSlow"] * np.exp(-p["KSlow"] * x),
    "twoPhaseAssociation": lambda x, p: p["Y0"] - p["SpanFast"] * np.expm1(-p["KFast"] * x) - p["SpanSlow"] * np.expm1(-p["KSlow"] * x),
    "exponentialGrowth": lambda x, p: p["Y0"] * np.exp(p["K"] * x),
    "exponentialPlateau": lambda x, p: p["YM"] - (p["YM"] - p["Y0"]) * np.exp(-p["K"] * x),
    "logisticGrowth": lambda x, p: p["YM"] * p["Y0"] / ((p["YM"] - p["Y0"]) * np.exp(-p["K"] * x) + p["Y0"]),
    "gompertzGrowth": lambda x, p: p["YM"] * np.exp(np.log(p["Y0"] / p["YM"]) * np.exp(-p["K"] * x)),
    "betaGrowth": _beta_growth,
    "logGaussian": lambda x, p: np.where(
        x > 0, p["Amplitude"] * np.exp(-0.5 * (np.log(np.maximum(x, 1e-300) / p["Center"]) / p["Width"]) ** 2), 0.0
    ),
    "twoGaussians": lambda x, p: _bump(x, p["Amplitude1"], p["Center1"], p["Sigma1"]) + _bump(x, p["Amplitude2"], p["Center2"], p["Sigma2"]),
    "cumulativeGaussian": lambda x, p: 100 * special.ndtr((x - p["Mean"]) / p["SD"]),
    "straightLine": lambda x, p: p["YIntercept"] + p["Slope"] * x,
    "lineOrigin": lambda x, p: p["Slope"] * x,
    "horizontalLine": lambda x, p: np.full_like(x, p["Mean"], dtype=float),
    "segmental": _segments,
    "semilogX": lambda x, p: p["YIntercept"] + p["Slope"] * _log_x(x),
    "semilogY": lambda x, p: np.power(10.0, p["Slope"] * x + p["YIntercept"]),
    "powerLaw": lambda x, p: p["A"] * np.power(x, p["B"]),
    "cubic": _polynomial,
    "quartic": _polynomial,
    "quintic": _polynomial,
    "sextic": _polynomial,
    "sineWave": _wave,
    "sineBaseline": lambda x, p: p["Baseline"] + _wave(x, p),
    "dampedSine": lambda x, p: np.exp(-p["K"] * x) * _wave(x, p),
}
# Equations whose X must be above zero, not only zero or more.
ABOVE_ZERO = {"semilogX", "powerLaw"}


def _line(x, y):
    slope, intercept = np.polyfit(x, y, 1) if np.ptp(x) > 0 else (0.0, float(np.mean(y)))
    return float(intercept), float(slope)


def _guess(key, x, y, start, scale):
    """Starting values for one equation. ``start`` holds features most curves share."""
    left, right, half, rate, span = (start[k] for k in ("left", "right", "half", "rate", "span"))
    low, high = float(y.min()), float(y.max())
    if key in ("threePL", "threePLInhibition", "normalizedResponse"):
        rising = right >= left
        name = "IC50" if key == "threePLInhibition" else "EC50"
        place = {"Log" + name: half} if scale == "log" else {name: half if half > 0 else span / 10}
        if key == "normalizedResponse":
            return dict(place, HillSlope=1.0 if rising else -1.0)
        flip = rising == (key == "threePLInhibition")
        return dict(Bottom=high if flip else low, Top=low if flip else high, **place)
    positive = x[x > 0]
    near, far = np.quantile(positive, [0.25, 0.75])
    if key == "biphasic":
        return dict(Bottom=left, Top=right, Fraction=0.5, EC50_1=near, EC50_2=far)
    if key == "bellShaped":
        peak = high if high - left >= left - low else low
        return dict(Base=left, Rise=2 * (peak - left), Fall=2 * (peak - left) - (right - left), EC50_1=near, EC50_2=far)
    if key in ("oneSiteHill", "allosteric"):
        names = ("Bmax", "Kd") if key == "oneSiteHill" else ("Vmax", "Khalf")
        return {names[0]: 1.1 * right, names[1]: half if half > 0 else span / 2, "h": 1.0}
    if key == "twoSiteBinding":
        return dict(BmaxHi=right / 2, KdHi=near / 2, BmaxLo=right, KdLo=2 * far)
    if key in ("nonspecificBinding", "straightLine"):
        intercept, slope = _line(x, y)
        return dict(NS=slope, Background=intercept) if key == "nonspecificBinding" else dict(YIntercept=intercept, Slope=slope)
    if key == "substrateInhibition":
        top = float(x[np.argmax(y)]) or far
        return dict(Vmax=2 * high, Km=top / 2, Ki=2 * top)
    if key == "onePhaseAssociation":
        return dict(Y0=left, Plateau=right, K=rate)
    if key in ("plateauDecay", "plateauAssociation"):
        moved = x[np.abs(y - left) > 0.15 * max(abs(right - left), 1e-300)]
        onset = float(moved.min()) if moved.size else half
        before = x[x < onset]
        onset = float(before.max()) if before.size else onset
        return dict(X0=onset, Y0=left, Plateau=right, K=np.log(2) / max(half - onset, span / 50))
    if key in ("twoPhaseDecay", "twoPhaseAssociation"):
        change = (left - right) if key == "twoPhaseDecay" else (right - left)
        first = dict(Plateau=right) if key == "twoPhaseDecay" else dict(Y0=left)
        return dict(first, SpanFast=change / 2, KFast=4 * rate, SpanSlow=change / 2, KSlow=rate / 3)
    if key in ("exponentialGrowth", "semilogY"):
        good = y > 0
        if good.sum() < 2:
            return dict(Y0=left or 1.0, K=1 / span) if key == "exponentialGrowth" else dict(YIntercept=0.0, Slope=0.0)
        a, b = _line(x[good], np.log(y[good]))
        if key == "exponentialGrowth":
            return dict(Y0=float(np.exp(a)), K=b)
        return dict(YIntercept=a / np.log(10), Slope=b / np.log(10))
    if key in ("exponentialPlateau", "logisticGrowth", "gompertzGrowth"):
        first = left if left > 0 or key == "exponentialPlateau" else max(high * 0.01, 1e-300)
        if key == "exponentialPlateau":
            return dict(YM=right, Y0=left, K=rate)
        middle = max(half, span / 50)
        steep = np.log(max(high / first - 1, 1.5)) if key == "logisticGrowth" else np.log(max(np.log(max(high / first, 1.5)) / np.log(2), 1.5))
        return dict(YM=1.05 * high, Y0=first, K=float(steep / middle))
    if key == "betaGrowth":
        end = float(x[np.argmax(y)]) or span
        return dict(Ym=high, Te=end, Tm=0.6 * end)
    if key == "logGaussian":
        i = int(np.argmax(np.where(x > 0, np.abs(y), -1)))
        wide = positive[np.abs(y[x > 0]) >= abs(y[i]) / 2]
        width = float(np.log(wide.max() / wide.min())) / 2.355 if wide.size > 1 else 0.5
        return dict(Amplitude=float(y[i]), Center=float(x[i]), Width=width or 0.5)
    if key == "twoGaussians":
        i = int(np.argmax(np.abs(y)))
        width = span / 12
        rest = y - _bump(x, y[i], x[i], width)
        away = np.where(np.abs(x - x[i]) > 1.5 * width, np.abs(rest), -1)
        j = int(np.argmax(away))
        return dict(Amplitude1=y[i], Center1=x[i], Sigma1=width, Amplitude2=y[j], Center2=x[j], Sigma2=width)
    if key == "cumulativeGaussian":
        middle = float(x[np.argmin(np.abs(y - 50))])
        inner = x[(y > 16) & (y < 84)]
        return dict(Mean=middle, SD=float(np.ptp(inner)) / 2 if inner.size > 1 and np.ptp(inner) > 0 else span / 6)
    if key == "lineOrigin":
        return dict(Slope=float(x @ y / (x @ x)) if x @ x > 0 else 1.0)
    if key == "horizontalLine":
        return dict(Mean=float(y.mean()))
    if key == "segmental":
        best = None
        for joint in np.quantile(x, np.linspace(0.1, 0.9, 33)):
            basis = np.column_stack((np.ones_like(x), np.minimum(x, joint), np.maximum(x - joint, 0)))
            coef, *_ = np.linalg.lstsq(basis, y, rcond=None)
            miss = float(np.sum((y - basis @ coef) ** 2))
            if best is None or miss < best[0]:
                best = (miss, coef, joint)
        _, (a, b, c), joint = best
        return dict(Intercept1=a, Slope1=b, X0=joint, Slope2=c)
    if key == "semilogX":
        intercept, slope = _line(np.log10(x), y)
        return dict(YIntercept=intercept, Slope=slope)
    if key == "powerLaw":
        good = y * np.sign(np.median(y) or 1.0) > 0
        if good.sum() < 2:
            return dict(A=1.0, B=1.0)
        a, b = _line(np.log(x[good]), np.log(np.abs(y[good])))
        return dict(A=float(np.exp(a) * np.sign(np.median(y) or 1.0)), B=b)
    if key in ("sineWave", "sineBaseline", "dampedSine"):
        # Try many wavelengths. Each one is a straight least-squares problem.
        gap = np.median(np.diff(np.unique(x)))
        best = None
        for wavelength in 1 / np.linspace(0.3 / span, min(0.5 / gap, 200 / span), 1200):
            turn = 2 * np.pi * x / wavelength
            basis = [np.sin(turn), np.cos(turn)] + ([np.ones_like(x)] if key == "sineBaseline" else [])
            basis = np.column_stack(basis)
            coef, *_ = np.linalg.lstsq(basis, y, rcond=None)
            miss = float(np.sum((y - basis @ coef) ** 2))
            if best is None or miss < best[0]:
                best = (miss, coef, wavelength)
        _, coef, wavelength = best
        wave = dict(Amplitude=float(np.hypot(coef[0], coef[1])) or 1.0, Wavelength=float(wavelength),
                    PhaseShift=float(np.arctan2(coef[1], coef[0])))
        if key == "sineBaseline":
            return dict(Baseline=float(coef[2]), **wave)
        return dict(wave, Amplitude=1.5 * wave["Amplitude"], K=1 / span) if key == "dampedSine" else wave
    raise InvalidInputError(f"No starting values for {key}.")


def starting_values(key: str, x: np.ndarray, y: np.ndarray, scale: str = "linear") -> dict[str, float]:
    spec = CATALOG[key]
    if key in ABOVE_ZERO and np.any(x <= 0):
        raise InvalidInputError(f"{spec.label} requires X above 0.")
    if spec.nonnegative and scale != "log" and np.any(x < 0):
        raise InvalidInputError(f"{spec.label} requires X ≥ 0.")
    span = float(np.ptp(x))
    if span <= 0:
        raise InvalidInputError(
            f"{spec.label} requires more than one distinct X value."
        )
    left, right = float(np.mean(y[x == x.min()])), float(np.mean(y[x == x.max()]))
    if key in ("quadratic", "cubic", "quartic", "quintic", "sextic"):
        # Linear in all coefficients. Scaling X keeps high powers comparable.
        size = float(np.abs(x).max())
        basis = np.vander(x / size, len(spec.parameters), increasing=True)
        coef = np.linalg.lstsq(basis, y, rcond=None)[0] / size ** np.arange(len(spec.parameters))
        return dict(zip(spec.parameters, map(float, coef)))
    if key in ("gaussianPeak", "lorentzianPeak"):
        baseline = (left + right) / 2
        peak = int(np.argmax(np.abs(y - baseline)))
        amplitude = float(y[peak] - baseline)
        center = float(x[peak])
        high = x[(y - baseline) * np.sign(amplitude) >= abs(amplitude) / 2]
        half_width = float(np.ptp(high)) / 2 if high.size > 1 else span / 10
        width = half_width or span / 10
        params = dict(Baseline=baseline, Amplitude=amplitude, Center=center)
        if key == "gaussianPeak":
            params["Sigma"] = width / np.sqrt(2 * np.log(2))
        else:
            params["HWHM"] = width
        return params
    if key in ("oneSiteBinding", "oneSiteTotal"):
        params = dict(Bmax=right, Kd=float(np.median(x[x > 0])))
        if key == "oneSiteTotal":
            params["NS"] = 0.0
        return params
    if key not in ("associationZero", "decayZero", "onePhaseDecay"):
        half = float(x[np.argmin(np.abs(y - (left + right) / 2))])
        elapsed = half - float(x.min())
        rate = float(np.log(2)) / (elapsed if elapsed > 0 else span / 2)
        found = _guess(key, x, y, dict(left=left, right=right, half=half, rate=rate, span=span), scale)
        return {name: float(value) for name, value in found.items()}
    # Start near the observed half change, independent of input row order.
    origin = 0.0 if key == "associationZero" else left
    limit = 0.0 if key == "decayZero" else right
    half = float(x[np.argmin(np.abs(y - (origin + limit) / 2))])
    elapsed = half if key == "associationZero" else half - float(x.min())
    rate = float(np.log(2)) / (elapsed if elapsed > 0 else span / 2)
    if key == "associationZero":
        return dict(Plateau=right, K=rate)
    if key == "decayZero":
        return dict(Y0=left, K=rate)
    return dict(Y0=left, Plateau=right, K=rate)
