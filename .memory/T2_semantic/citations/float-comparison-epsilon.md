# Floating-point comparison epsilon

**Citation key:** `float-comparison-epsilon`
**Recorded:** 2026-12-02 (megaloop STAGE 3)

`1e-12` is a floating-point comparison tolerance, **not a strategy
parameter.** It exists so that a gross-exposure sum that equals its cap to
within double-precision rounding is not treated as a breach (which would
raise in `engine_cs`) or scaled down pointlessly.

It is not tunable in any sense that affects a result: at 1e-12 on weights of
order 1, it is ~4 orders of magnitude below the smallest economically
meaningful weight difference and ~4 above double-precision epsilon. No
citation is possible or appropriate; this note exists because the
magic-number hook cannot distinguish a tolerance from a parameter, and
silently exempting it would be worse than saying so.
