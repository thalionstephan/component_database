"""Ideal-gas mixture properties for the anode gas (H2 / N2 / H2O).

The enthalpy polynomials are the ones of the GT library objects used in the test model
(h2-vap, n2-vap, h2o-vap: h(T) - h(Tref) = sum a_i (T-Tref)^i, Tref = 298.15 K), so the
reference calculations here use the same caloric data as the GT solver.
"""
from __future__ import annotations

import math

R_UNIV = 8314.462618  # J/(kmol K)
T_REF = 298.15

SPECIES = {
    #        M [kg/kmol]  enthalpy coefficients a1..a5 (J/kg, T - Tref)
    "h2-vap": (2.01588, (14258.04, 0.2359437, 0.000477612, -1.41967e-07, 1.36409e-11)),
    "n2-vap": (28.0134, (1036.447, 0.05841124, 5.42523e-05, -3.14029e-08, 4.79288e-12)),
    "h2o-vap": (18.01528, (1864.904, 0.186282, 0.000179564, -8.80384e-08, 1.22581e-11)),
}

# Gas of the Pierburg flowcharts and of the test model's "Hydrogen" mixture (volume fractions)
FLOWCHART_GAS = {"h2-vap": 0.80, "n2-vap": 0.199, "h2o-vap": 0.001}


def _cp_species(name: str, T: float) -> float:
    a = SPECIES[name][1]
    d = T - T_REF
    return sum((i + 1) * a[i] * d ** i for i in range(5))


def _h_species(name: str, T: float) -> float:
    a = SPECIES[name][1]
    d = T - T_REF
    return sum(a[i] * d ** (i + 1) for i in range(5))


def mass_fractions(mole_fr: dict) -> dict:
    tot = sum(x * SPECIES[s][0] for s, x in mole_fr.items())
    return {s: x * SPECIES[s][0] / tot for s, x in mole_fr.items()}


def mixture_props(mole_fr: dict, T: float) -> dict:
    """Molar mass, gas constant, cp, cv, kappa at temperature T (K) for mole fractions."""
    s = sum(mole_fr.values())
    x = {k: v / s for k, v in mole_fr.items()}
    M = sum(x[k] * SPECIES[k][0] for k in x)
    y = mass_fractions(x)
    cp = sum(y[k] * _cp_species(k, T) for k in y)
    R = R_UNIV / M
    return dict(M=M, R=R, cp=cp, cv=cp - R, kappa=cp / (cp - R), mass_fr=y, mole_fr=x)


def enthalpy(mole_fr: dict, T: float) -> float:
    y = mass_fractions({k: v / sum(mole_fr.values()) for k, v in mole_fr.items()})
    return sum(y[k] * _h_species(k, T) for k in y)


def temperature_from_enthalpy(mole_fr: dict, h: float, T_guess: float = 350.0) -> float:
    T = T_guess
    for _ in range(50):
        f = enthalpy(mole_fr, T) - h
        cp = mixture_props(mole_fr, T)["cp"]
        dT = f / cp
        T -= dT
        if abs(dT) < 1e-6:
            break
    return T


def isentropic_outlet_T(mole_fr: dict, T1: float, pr: float) -> float:
    """Isentropic outlet temperature for pressure ratio pr (ideal gas, variable cp)."""
    R = mixture_props(mole_fr, T1)["R"]
    # integrate ds = cp dT/T - R dp/p = 0 with small steps
    target = R * math.log(pr)
    T, s, n = T1, 0.0, 200
    # bracket by stepping
    T2 = T1 * pr ** (R / mixture_props(mole_fr, T1)["cp"])
    for _ in range(30):
        # Simpson integral of cp/T from T1 to T2
        h = (T2 - T1) / n
        acc = 0.0
        for i in range(n + 1):
            Ti = T1 + i * h
            w = 1 if i in (0, n) else (4 if i % 2 else 2)
            acc += w * mixture_props(mole_fr, Ti)["cp"] / Ti
        integral = acc * h / 3.0
        cp2 = mixture_props(mole_fr, T2)["cp"]
        dT = (integral - target) / (cp2 / T2)
        T2 -= dT
        if abs(dT) < 1e-7:
            break
    return T2


def outlet_T_from_efficiency(mole_fr: dict, T1: float, pr: float, eta_s: float) -> float:
    """Outlet temperature for isentropic efficiency eta_s (all shaft work into the gas)."""
    T2s = isentropic_outlet_T(mole_fr, T1, pr)
    dh_s = enthalpy(mole_fr, T2s) - enthalpy(mole_fr, T1)
    return temperature_from_enthalpy(mole_fr, enthalpy(mole_fr, T1) + dh_s / eta_s, T2s)


def density(mole_fr: dict, p_pa: float, T: float) -> float:
    return p_pa / (mixture_props(mole_fr, T)["R"] * T)


if __name__ == "__main__":
    g = mixture_props(FLOWCHART_GAS, 353.15)
    print({k: (round(v, 4) if isinstance(v, float) else v) for k, v in g.items()})
    for p in (1.22e5, 2.035e5, 2.85e5):
        print(p, density(FLOWCHART_GAS, p, 353.15))
    print(outlet_T_from_efficiency(FLOWCHART_GAS, 353.15, 1.1, 0.3))
