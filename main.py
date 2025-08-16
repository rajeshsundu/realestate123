from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from typing import List, Literal, Optional, Dict
from math import exp
from datetime import datetime

app = FastAPI(title="Real Estate Valuation API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

LandType = Literal["residential", "commercial", "industrial"]

class HedonicFactor(BaseModel):
    name: str
    score: float = Field(ge=0.0, le=1.0)
    weight: float

class EstimateRequest(BaseModel):
    pincode: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    land_type: LandType = "residential"
    plot_size_sqft: Optional[float] = None

class Baseline(BaseModel):
    pps: float
    method: str = "weighted_median"
    range: List[float]

class Hedonic(BaseModel):
    land_type: LandType
    score: float
    breakdown: List[HedonicFactor]

class MomentumSignal(BaseModel):
    type: Literal["permit", "poi", "news", "infra"]
    detail: str

class Momentum(BaseModel):
    score: float
    signals: List[MomentumSignal] = []

class EstimateResponse(BaseModel):
    fair_pps: float
    range: List[float]
    confidence: float
    hedonic: Hedonic
    momentum: Momentum
    baseline: Baseline
    citations: List[str] = []
    debug: Dict[str, float] = {}

# ---- Mock data and helpers ----
CITY_CONFIG = {
    "default": {
        "tau_days": 90.0,
        "delta_km": 1.5,
        "beta": 0.6,
        "hedonic_cap_low": -0.15,
        "hedonic_cap_high": 0.25,
        "rera_premium": 0.12,
    }
}

def clamp(x, lo, hi):
    return max(lo, min(hi, x))

def hedonic_weights(land_type: LandType):
    if land_type == "residential":
        return [
            ("Connectivity", 0.30),
            ("Schools", 0.15),
            ("SafetyTraffic", 0.10),
            ("Parks", 0.10),
            ("JobsProximity", 0.10),
            ("Utilities", 0.10),
            ("FloodRisk", -0.10),
            ("Noise", -0.05),
        ]
    if land_type == "commercial":
        return [
            ("Footfall", 0.30),
            ("Transit", 0.20),
            ("Parking", 0.10),
            ("CompetitionDensity", 0.10),
            ("PowerReliability", 0.10),
            ("Zoning", 0.10),
            ("Accessibility", 0.10),
        ]
    return [
        ("HighwayRail", 0.30),
        ("PowerWater", 0.20),
        ("Zoning", 0.20),
        ("LaborAccess", 0.15),
        ("Restrictions", -0.15),
    ]

def mock_listing_samples(pincode: Optional[str], land_type: LandType):
    # Demo samples in ₹/sqft with recency weight and distance weight baked into 'w'
    samples = [
        {"pps": 3200, "w_src": 1.0, "days": 10, "dist_km": 0.5},
        {"pps": 3400, "w_src": 0.9, "days": 25, "dist_km": 0.8},
        {"pps": 2950, "w_src": 0.8, "days": 40, "dist_km": 1.2},
        {"pps": 3600, "w_src": 1.1, "days": 5, "dist_km": 0.3},
        {"pps": 4100, "w_src": 0.7, "days": 120, "dist_km": 2.0}, # older, farther
    ]
    return samples

def weighted_median(values, weights):
    # sort by value
    pairs = sorted(zip(values, weights), key=lambda x: x[0])
    total = sum(weights)
    cum = 0.0
    for v, w in pairs:
        cum += w
        if cum >= total / 2:
            return v
    return pairs[-1][0]

@app.get("/health")
def health():
    return {"ok": True, "ts": datetime.utcnow().isoformat()}

@app.post("/v1/estimate", response_model=EstimateResponse)
def estimate(req: EstimateRequest):
    cfg = CITY_CONFIG["default"]

    # 1) Baseline via weighted median with decays
    samples = mock_listing_samples(req.pincode, req.land_type)
    tau = cfg["tau_days"]
    delta = cfg["delta_km"]

    values, weights = [], []
    for s in samples:
        w_time = exp(-s["days"]/tau)
        w_dist = exp(-s["dist_km"]/delta)
        w = s["w_src"] * w_time * w_dist
        values.append(s["pps"])
        weights.append(w)

    baseline_pps = weighted_median(values, weights)
    # dispersion proxy (coefficient of variation using a simple std approx)
    mean_v = sum(values)/len(values)
    var_v = sum((v-mean_v)**2 for v in values)/len(values)
    std_v = var_v**0.5
    cv = std_v / mean_v if mean_v else 0.2

    baseline = Baseline(pps=baseline_pps, range=[baseline_pps*(1-cv), baseline_pps*(1+cv)])

    # 2) Hedonic score (mocked factors normalized around 0.5 with small variance)
    factors = []
    score_sum = 0.0
    for name, w in hedonic_weights(req.land_type):
        # Create pseudo score; in real impl, compute from OSM/permits/etc.
        base = 0.5
        jitter = (hash(name) % 7 - 3) * 0.02  # deterministic small jitter
        sc = clamp(base + jitter, 0.0, 1.0)
        factors.append(HedonicFactor(name=name, score=sc, weight=w))
        score_sum += sc * w

    # normalize positive+negative weights to 0..1 composite: map sum(W*X) from [-sum(negW), sum(posW)]
    pos_w = sum(max(0.0, w) for _, w in hedonic_weights(req.land_type))
    neg_w = -sum(min(0.0, w) for _, w in hedonic_weights(req.land_type))
    denom = pos_w + neg_w if (pos_w + neg_w) else 1.0
    raw = score_sum
    # map raw in [-neg_w, pos_w] to [0,1]
    hedonic_score = (raw + neg_w) / denom
    hedonic = Hedonic(land_type=req.land_type, score=clamp(hedonic_score, 0.0, 1.0), breakdown=factors)

    # 3) Hedonic price adjustment with caps
    beta = cfg["beta"]
    hedonic_mu_city = 0.5  # assume mid for prototype
    adj = beta * (hedonic.score - hedonic_mu_city)
    adj = clamp(adj, cfg["hedonic_cap_low"], cfg["hedonic_cap_high"])

    # 4) Development momentum (mock composite 0..100)
    # For demo, tie to hedonic slightly and sample count
    n_eff = sum(weights)
    momentum_val = clamp(50 + (hedonic.score - 0.5)*40 + min(n_eff, 5)*2, 0, 100)
    momentum = Momentum(score=momentum_val, signals=[
        MomentumSignal(type="news", detail="Prototype: signals will include permits, OSM growth, infra announcements."),
    ])

    # 5) Final fair value + range
    fair_pps = baseline_pps * (1.0 + adj)
    gamma = 1.0
    lo = fair_pps * (1 - gamma*cv)
    hi = fair_pps * (1 + gamma*cv)

    # 6) Confidence (0..1) using n_eff, dispersion and sales presence proxy)
    coverage = 0.6
    sales_presence = 0.4
    conf = 0.2* (0.0 if n_eff <= 0 else (1.0 if n_eff>2 else 0.5)) + 0.3*(1.0/(cv+1e-6)) * 0.2 + 0.3*coverage + 0.2*sales_presence
    conf = clamp(conf, 0.0, 1.0)

    return EstimateResponse(
        fair_pps=round(fair_pps, 2),
        range=[round(lo,2), round(hi,2)],
        confidence=round(conf, 2),
        hedonic=hedonic,
        momentum=momentum,
        baseline=baseline,
        citations=[],
        debug={"n_eff": round(n_eff,2), "cv": round(cv,3)}
    )
