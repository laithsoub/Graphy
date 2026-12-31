"""Model metadata shared with the desktop. Formulas are labels, never evaluated."""

import json
from dataclasses import dataclass
from importlib.resources import files

import numpy as np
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
            return tuple("LogEC50" if p == "EC50" else p for p in self.parameters)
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


def _quadratic(x, p):
    return p["A"] + x * (p["B"] + x * p["C"])


CURVES = {
    "associationZero": _association,
    "onePhaseDecay": _decay,
    "decayZero": _decay,
    "oneSiteBinding": _binding,
    "oneSiteTotal": _binding,
    "gaussianPeak": _gaussian,
    "lorentzianPeak": _lorentzian,
    "quadratic": _quadratic,
}


def starting_values(key: str, x: np.ndarray, y: np.ndarray) -> dict[str, float]:
    spec = CATALOG[key]
    if spec.nonnegative and np.any(x < 0):
        raise InvalidInputError(f"{spec.label} requires X ≥ 0.")
    span = float(np.ptp(x))
    if span <= 0:
        raise InvalidInputError(
            f"{spec.label} requires more than one distinct X value."
        )
    left, right = float(np.mean(y[x == x.min()])), float(np.mean(y[x == x.max()]))
    if key == "quadratic":
        # Linear in all coefficients. Least squares also handles repeated X values.
        a, b, c = np.linalg.lstsq(
            np.column_stack((np.ones_like(x), x, x * x)), y, rcond=None
        )[0]
        return dict(A=float(a), B=float(b), C=float(c))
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
