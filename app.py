import math
import random
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple
import json
import os
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st

st.set_page_config(
    page_title="HowScore",
    page_icon="🔍",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.markdown(
    """
    <style>
    .block-container { padding-top: 1.4rem; padding-bottom: 2.5rem; }
    .hero-badge {
        display: inline-block;
        padding: 0.25rem 0.7rem;
        border-radius: 999px;
        font-size: 0.8rem;
        font-weight: 600;
        background: rgba(56, 189, 248, 0.14);
        color: #38bdf8;
        border: 1px solid rgba(56, 189, 248, 0.35);
        margin-bottom: 0.4rem;
    }
    .status-pill-live {
        display: inline-block;
        padding: 0.18rem 0.55rem;
        border-radius: 6px;
        font-size: 0.75rem;
        font-weight: 600;
        background: rgba(34, 197, 94, 0.15);
        color: #22c55e;
        border: 1px solid rgba(34, 197, 94, 0.35);
        margin-right: 0.35rem;
    }
    .status-pill-sim {
        display: inline-block;
        padding: 0.18rem 0.55rem;
        border-radius: 6px;
        font-size: 0.75rem;
        font-weight: 600;
        background: rgba(245, 158, 11, 0.15);
        color: #f59e0b;
        border: 1px solid rgba(245, 158, 11, 0.35);
        margin-right: 0.35rem;
    }
    .kpi-card {
        background: linear-gradient(135deg, rgba(30,41,59,0.85), rgba(15,23,42,0.95));
        border: 1px solid rgba(148, 163, 184, 0.22);
        border-radius: 14px;
        padding: 1.15rem 1.3rem;
        margin-bottom: 0.9rem;
    }
    .kpi-number {
        font-size: 2.6rem;
        font-weight: 800;
        line-height: 1.05;
        margin: 0.2rem 0;
    }
    .game-card {
        background: rgba(30, 41, 59, 0.55);
        border: 1px solid rgba(148, 163, 184, 0.2);
        border-radius: 12px;
        padding: 1rem 1.1rem;
        margin-bottom: 0.85rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


DOMAINS: Dict[str, Dict[str, Any]] = {
    "football": {
        "label": "Football (Opta + Bundesliga Match Facts)",
        "short": "Football / Opta",
        "feed": "Opta MA1_Detailed + Bundesliga Match Facts",
        "entities": [
            "Eintracht Frankfurt vs. VfB Stuttgart",
            "SC Freiburg vs. Borussia Dortmund",
            "Bayern Munich vs. Bayer Leverkusen",
            "RB Leipzig vs. Eintracht Frankfurt",
        ],
        "presets": [
            "Will the home side win their upcoming Bundesliga fixture?",
            "Will total match goals exceed 2.5 based on rolling xG & pressing?",
            "Can the high-pressing side force an early first-half turnover goal?",
        ],
        "features": [
            {
                "key": "opta_power_diff",
                "name": "Opta Power Rating Gap",
                "unit": "pts",
                "min": -15.0,
                "max": 15.0,
                "step": 0.5,
                "neutral": 0.0,
                "scale": 7.5,
                "desc": "Pre-match Opta contestant power differential (Home minus Away).",
            },
            {
                "key": "xg_diff_5g",
                "name": "Rolling 5-Game xG Diff",
                "unit": "xG/90",
                "min": -1.5,
                "max": 1.5,
                "step": 0.05,
                "neutral": 0.0,
                "scale": 0.75,
                "desc": "Non-penalty expected goal differential over last 5 matches.",
            },
            {
                "key": "bundesliga_ppda",
                "name": "Bundesliga Pressing Index",
                "unit": "idx",
                "min": -1.0,
                "max": 1.0,
                "step": 0.05,
                "neutral": 0.0,
                "scale": 0.55,
                "desc": "Normalized PPDA & high-sprint turnover efficiency (+ favors home).",
            },
            {
                "key": "squad_fitness",
                "name": "Key Lineup Availability",
                "unit": "%",
                "min": 60.0,
                "max": 100.0,
                "step": 1.0,
                "neutral": 85.0,
                "scale": 10.0,
                "desc": "Weighted minutes availability of starting XI from MA1 squad feed.",
            },
            {
                "key": "pitch_wind_penalty",
                "name": "Crosswind / Wet Pitch Drag",
                "unit": "km/h",
                "min": 0.0,
                "max": 60.0,
                "step": 2.0,
                "neutral": 15.0,
                "scale": 18.0,
                "desc": "Stadium surface wind & rain slowing short-passing tempo.",
            },
        ],
    },
    "aviation": {
        "label": "Aviation & Flights (Flightradar24)",
        "short": "Flightradar24",
        "feed": "Flightradar24 Live Telemetry + Arrival METAR",
        "entities": [
            "LH760 (Frankfurt FRA -> Delhi DEL)",
            "AI120 (Frankfurt FRA -> Delhi DEL)",
            "BA117 (London LHR -> New York JFK)",
            "SQ325 (Frankfurt FRA -> Singapore SIN)",
        ],
        "presets": [
            "Will this flight arrive within 15 minutes of its scheduled gate time?",
            "Is the aircraft likely to enter an arrival holding pattern?",
            "Will tailwinds recover the current departure turnaround delay?",
        ],
        "features": [
            {
                "key": "inbound_delay",
                "name": "Inbound Turnaround Delay",
                "unit": "min",
                "min": -10.0,
                "max": 90.0,
                "step": 2.0,
                "neutral": 8.0,
                "scale": 25.0,
                "desc": "Late arrival of previous airframe rotation on Flightradar24.",
            },
            {
                "key": "groundspeed_delta",
                "name": "Cruise Groundspeed Gain",
                "unit": "kts",
                "min": -60.0,
                "max": 80.0,
                "step": 5.0,
                "neutral": 5.0,
                "scale": 30.0,
                "desc": "Actual ADS-B groundspeed minus planned still-air true airspeed.",
            },
            {
                "key": "hub_congestion",
                "name": "Arrival Runway Queue Load",
                "unit": "%",
                "min": 10.0,
                "max": 100.0,
                "step": 5.0,
                "neutral": 45.0,
                "scale": 22.0,
                "desc": "Active approach sequencing density within 80 NM of destination.",
            },
            {
                "key": "dest_crosswind",
                "name": "Destination Crosswind Component",
                "unit": "kts",
                "min": 0.0,
                "max": 42.0,
                "step": 1.0,
                "neutral": 10.0,
                "scale": 11.0,
                "desc": "Live runway crosswind component at arrival airport.",
            },
            {
                "key": "buffer_margin",
                "name": "Schedule Block Padding",
                "unit": "min",
                "min": 0.0,
                "max": 45.0,
                "step": 2.0,
                "neutral": 18.0,
                "scale": 12.0,
                "desc": "Airline timetable buffer built into scheduled block duration.",
            },
        ],
    },
    "weather": {
        "label": "Weather & Atmosphere (Open-Meteo)",
        "short": "Open-Meteo",
        "feed": "Open-Meteo Live Atmospheric Forecast API",
        "entities": [
            "Frankfurt am Main, DE (50.11°N, 8.68°E)",
            "Bengaluru, IN (12.97°N, 77.59°E)",
            "London Heathrow, UK (51.47°N, 0.45°W)",
            "Tokyo Haneda, JP (35.55°N, 139.78°E)",
        ],
        "presets": [
            "Will measurable rain or convective showers occur in the next 3 hours?",
            "Will wind gusts exceed safe outdoor event thresholds (45 km/h)?",
            "Is rapid atmospheric destabilization building right now?",
        ],
        "features": [
            {
                "key": "precip_prob",
                "name": "Model Precipitation Probability",
                "unit": "%",
                "min": 0.0,
                "max": 100.0,
                "step": 2.0,
                "neutral": 30.0,
                "scale": 28.0,
                "desc": "Ensemble hourly precipitation likelihood from Open-Meteo.",
            },
            {
                "key": "pressure_drop",
                "name": "3-Hour Barometric Drop",
                "unit": "hPa",
                "min": -6.0,
                "max": 8.0,
                "step": 0.2,
                "neutral": 0.5,
                "scale": 2.5,
                "desc": "Surface pressure fall over the past 3 hours (+ means falling).",
            },
            {
                "key": "humidity_850",
                "name": "Relative Humidity",
                "unit": "%",
                "min": 20.0,
                "max": 100.0,
                "step": 2.0,
                "neutral": 62.0,
                "scale": 18.0,
                "desc": "Near-surface moisture saturation feeding cloud development.",
            },
            {
                "key": "wind_gusts",
                "name": "Peak Wind Gust Speed",
                "unit": "km/h",
                "min": 5.0,
                "max": 95.0,
                "step": 2.0,
                "neutral": 22.0,
                "scale": 20.0,
                "desc": "10-meter maximum wind gusts measured/forecasted.",
            },
            {
                "key": "cloud_cover",
                "name": "Total Cloud Cover",
                "unit": "%",
                "min": 0.0,
                "max": 100.0,
                "step": 5.0,
                "neutral": 50.0,
                "scale": 25.0,
                "desc": "Column-integrated cloud fraction blocking surface heating.",
            },
        ],
    },
    "traffic": {
        "label": "Commute & Road Traffic (TomTom + Weather)",
        "short": "TomTom Traffic",
        "feed": "TomTom Flow Segment API + Open-Meteo Road Wetness",
        "entities": [
            "Bengaluru Outer Ring Road (Silk Board -> Marathahalli)",
            "Frankfurt A5 / Frankfurter Kreuz Corridor",
            "London M25 Western Orbital Segment",
            "New York I-278 Brooklyn-Queens Expressway",
        ],
        "presets": [
            "Will the evening commute take more than 45 minutes across this corridor?",
            "Is severe bottleneck congestion likely to build within 45 minutes?",
            "Will wet-road friction trigger cascading rush-hour delays?",
        ],
        "features": [
            {
                "key": "speed_ratio",
                "name": "Current vs. Free-Flow Speed",
                "unit": "%",
                "min": 20.0,
                "max": 100.0,
                "step": 2.0,
                "neutral": 75.0,
                "scale": 20.0,
                "desc": "Live traffic speed as percentage of uncongested free-flow speed.",
            },
            {
                "key": "active_incidents",
                "name": "Active Lane Incidents / Bottlenecks",
                "unit": "count",
                "min": 0.0,
                "max": 8.0,
                "step": 1.0,
                "neutral": 1.0,
                "scale": 2.0,
                "desc": "Verified collisions, breakdowns, or lane closures on corridor.",
            },
            {
                "key": "rain_intensity",
                "name": "Cross-API Rain Rate",
                "unit": "mm/h",
                "min": 0.0,
                "max": 25.0,
                "step": 0.5,
                "neutral": 1.0,
                "scale": 5.5,
                "desc": "Live Open-Meteo precipitation slowing braking distances.",
            },
            {
                "key": "peak_hour_load",
                "name": "Commute Wave Surge Index",
                "unit": "idx",
                "min": 0.0,
                "max": 1.0,
                "step": 0.05,
                "neutral": 0.5,
                "scale": 0.25,
                "desc": "Time-of-day commuter demand curve (0 = off-peak, 1 = peak).",
            },
            {
                "key": "transit_alt",
                "name": "Parallel Metro / Rail Capacity",
                "unit": "%",
                "min": 30.0,
                "max": 100.0,
                "step": 5.0,
                "neutral": 80.0,
                "scale": 18.0,
                "desc": "Operational availability of parallel mass transit relief.",
            },
        ],
    },
    "stocks": {
        "label": "Stock Market & Momentum (Twelve Data / Finnhub)",
        "short": "Market Telemetry",
        "feed": "Twelve Data / Finnhub Intraday Quote & Volume Feed",
        "entities": [
            "NVDA (NVIDIA Corp.)",
            "SAP.DE (SAP SE - XETRA)",
            "AIR.PA (Airbus SE)",
            "INFY (Infosys Ltd.)",
        ],
        "presets": [
            "Will this equity close above yesterday's settlement price?",
            "Is institutional buying volume confirming an upward breakout?",
            "Will intraday momentum hold above VWAP into the closing bell?",
        ],
        "features": [
            {
                "key": "intraday_return",
                "name": "Intraday Price Momentum",
                "unit": "%",
                "min": -5.0,
                "max": 5.0,
                "step": 0.1,
                "neutral": 0.0,
                "scale": 1.8,
                "desc": "Current session percentage change vs. prior close.",
            },
            {
                "key": "rel_volume",
                "name": "Relative Volume Spike (RVOL)",
                "unit": "x",
                "min": 0.3,
                "max": 3.5,
                "step": 0.1,
                "neutral": 1.0,
                "scale": 0.75,
                "desc": "Current volume pace divided by 20-day average volume.",
            },
            {
                "key": "vwap_spread",
                "name": "Distance from Intraday VWAP",
                "unit": "%",
                "min": -3.0,
                "max": 3.0,
                "step": 0.1,
                "neutral": 0.0,
                "scale": 1.1,
                "desc": "Price position above (+) or below (-) volume-weighted avg price.",
            },
            {
                "key": "sector_breadth",
                "name": "Benchmark Sector Index Trend",
                "unit": "%",
                "min": -3.0,
                "max": 3.0,
                "step": 0.1,
                "neutral": 0.0,
                "scale": 1.2,
                "desc": "Broader sector ETF/index performance dragging or lifting peers.",
            },
            {
                "key": "volatility_iv",
                "name": "Implied Volatility Regime",
                "unit": "pts",
                "min": 10.0,
                "max": 65.0,
                "step": 1.0,
                "neutral": 24.0,
                "scale": 14.0,
                "desc": "Options-implied annualized volatility (high IV dampens certainty).",
            },
        ],
    },
}


class GlassBoxNeuralModel:
    def __init__(self, domain_key: str):
        self.domain_key = domain_key
        configs = {
            "football": {
                "direct": np.array([0.55, 0.48, 0.34, 0.28, -0.22]),
                "W1": np.array(
                    [
                        [0.65, 0.55, 0.20, 0.15, -0.10],
                        [-0.25, 0.45, 0.70, 0.30, -0.35],
                        [0.30, -0.20, 0.15, 0.60, -0.45],
                        [0.50, 0.35, -0.15, 0.20, 0.15],
                    ]
                ),
                "b1": np.array([-0.15, -0.10, 0.05, -0.20]),
                "W2": np.array([0.42, 0.38, 0.26, 0.31]),
                "synergy": (1, 2, 0.28, "Interaction: High xG × Aggressive Pressing"),
                "bias": 0.06,
            },
            "aviation": {
                "direct": np.array([-0.62, 0.46, -0.44, -0.36, 0.34]),
                "W1": np.array(
                    [
                        [-0.70, 0.55, -0.20, -0.10, 0.45],
                        [-0.30, 0.25, -0.65, -0.50, 0.20],
                        [0.15, 0.60, -0.30, -0.25, 0.40],
                        [-0.45, -0.20, -0.40, -0.45, 0.15],
                    ]
                ),
                "b1": np.array([0.05, -0.10, -0.15, 0.0]),
                "W2": np.array([0.44, 0.40, 0.32, 0.35]),
                "synergy": (0, 2, -0.26, "Interaction: Late Inbound × Hub Queue"),
                "bias": 0.12,
            },
            "weather": {
                "direct": np.array([0.64, 0.44, 0.36, 0.28, 0.24]),
                "W1": np.array(
                    [
                        [0.60, 0.50, 0.45, 0.15, 0.25],
                        [0.25, 0.65, 0.35, 0.45, 0.15],
                        [0.45, 0.20, 0.55, 0.20, 0.40],
                        [-0.30, 0.35, 0.25, 0.55, 0.20],
                    ]
                ),
                "b1": np.array([-0.20, -0.15, -0.10, -0.05]),
                "W2": np.array([0.45, 0.38, 0.30, 0.27]),
                "synergy": (1, 2, 0.30, "Interaction: Pressure Drop × High Humidity"),
                "bias": -0.08,
            },
            "traffic": {
                "direct": np.array([-0.64, 0.48, 0.42, 0.38, -0.24]),
                "W1": np.array(
                    [
                        [-0.65, 0.50, 0.35, 0.40, -0.15],
                        [-0.35, 0.30, 0.65, 0.55, -0.20],
                        [-0.40, 0.60, 0.25, 0.35, -0.35],
                        [-0.25, 0.20, 0.45, 0.50, -0.30],
                    ]
                ),
                "b1": np.array([-0.10, -0.18, -0.12, -0.05]),
                "W2": np.array([0.44, 0.42, 0.34, 0.28]),
                "synergy": (2, 3, 0.32, "Interaction: Heavy Rain × Rush-Hour Wave"),
                "bias": 0.04,
            },
            "stocks": {
                "direct": np.array([0.52, 0.38, 0.46, 0.40, -0.26]),
                "W1": np.array(
                    [
                        [0.55, 0.60, 0.45, 0.25, -0.15],
                        [0.30, 0.45, 0.55, 0.50, -0.25],
                        [0.45, 0.25, 0.35, 0.55, -0.35],
                        [-0.20, 0.50, 0.40, 0.30, -0.45],
                    ]
                ),
                "b1": np.array([-0.15, -0.12, -0.08, -0.10]),
                "W2": np.array([0.42, 0.36, 0.33, 0.29]),
                "synergy": (0, 1, 0.31, "Interaction: Price Momentum × Volume Spike"),
                "bias": 0.02,
            },
        }
        self.cfg = configs[domain_key]

    @staticmethod
    def _gelu(x: np.ndarray) -> np.ndarray:
        return 0.5 * x * (1.0 + np.tanh(math.sqrt(2.0 / math.pi) * (x + 0.044715 * (x**3))))

    @staticmethod
    def _sigmoid(x: float) -> float:
        x_clamped = max(-15.0, min(15.0, float(x)))
        return 1.0 / (1.0 + math.exp(-x_clamped))

    def normalize(self, raw_values: Dict[str, float]) -> np.ndarray:
        feats = DOMAINS[self.domain_key]["features"]
        z = []
        for f in feats:
            val = float(raw_values[f["key"]])
            norm = (val - f["neutral"]) / f["scale"]
            z.append(max(-2.5, min(2.5, norm)))
        return np.array(z, dtype=float)

    def forward_parts(self, z: np.ndarray) -> Tuple[float, float, float]:
        linear_term = float(np.dot(self.cfg["direct"], z))
        hidden = self._gelu(self.cfg["W1"] @ z + self.cfg["b1"])
        mlp_term = float(np.dot(self.cfg["W2"], hidden))
        i_idx, j_idx, syn_w, _ = self.cfg["synergy"]
        synergy_logit = float(syn_w * math.tanh(z[i_idx] * z[j_idx]))
        main_logit = self.cfg["bias"] + linear_term + mlp_term
        total_logit = main_logit + synergy_logit
        prob = self._sigmoid(total_logit)
        return main_logit, synergy_logit, prob

    def predict_and_explain(self, raw_values: Dict[str, float]) -> Dict[str, Any]:
        feats = DOMAINS[self.domain_key]["features"]
        z = self.normalize(raw_values)
        z_base = np.zeros_like(z)

        _, _, base_prob = self.forward_parts(z_base)
        main_logit, _, final_prob = self.forward_parts(z)

        steps = 40
        eps = 1e-4
        grad_accum = np.zeros_like(z)
        for s in range(1, steps + 1):
            alpha = (s - 0.5) / steps
            z_interp = z_base + alpha * (z - z_base)
            for k in range(len(z)):
                z_plus = z_interp.copy()
                z_minus = z_interp.copy()
                z_plus[k] += eps
                z_minus[k] -= eps

                def prob_no_syn(vec: np.ndarray) -> float:
                    m_l, _, _ = self.forward_parts(vec)
                    return self._sigmoid(m_l)

                grad_accum[k] += (prob_no_syn(z_plus) - prob_no_syn(z_minus)) / (2.0 * eps)

        prob_no_syn_final = self._sigmoid(main_logit)
        raw_attributions = (z - z_base) * (grad_accum / steps)
        target_shift = prob_no_syn_final - base_prob
        attr_sum = float(np.sum(raw_attributions))
        if abs(attr_sum) > 1e-7:
            raw_attributions = raw_attributions * (target_shift / attr_sum)

        synergy_prob_shift = final_prob - prob_no_syn_final
        _, _, _, syn_label = self.cfg["synergy"]

        contributions = []
        for idx, f in enumerate(feats):
            contributions.append(
                {
                    "key": f["key"],
                    "name": f["name"],
                    "raw_value": raw_values[f["key"]],
                    "unit": f["unit"],
                    "neutral": f["neutral"],
                    "delta_pct": float(raw_attributions[idx] * 100.0),
                }
            )

        return {
            "base_prob_pct": float(base_prob * 100.0),
            "final_prob_pct": float(final_prob * 100.0),
            "contributions": contributions,
            "synergy_label": syn_label,
            "synergy_delta_pct": float(synergy_prob_shift * 100.0),
        }

    def sensitivity_curve(
        self, raw_values: Dict[str, float], target_key: str, points: int = 35
    ) -> pd.DataFrame:
        feats = DOMAINS[self.domain_key]["features"]
        target_meta = next(f for f in feats if f["key"] == target_key)
        xs = np.linspace(target_meta["min"], target_meta["max"], points)
        ys = []
        for x in xs:
            temp = dict(raw_values)
            temp[target_key] = float(x)
            z = self.normalize(temp)
            _, _, p = self.forward_parts(z)
            ys.append(p * 100.0)
        return pd.DataFrame(
            {
                target_meta["name"]: xs,
                "Predicted Probability (%)": ys,
            }
        )


CITY_COORDS = {
    "Frankfurt am Main, DE (50.11°N, 8.68°E)": (50.1109, 8.6821),
    "Bengaluru, IN (12.97°N, 77.59°E)": (12.9716, 77.5946),
    "London Heathrow, UK (51.47°N, 0.45°W)": (51.4700, -0.4543),
    "Tokyo Haneda, JP (35.55°N, 139.78°E)": (35.5494, 139.7798),
}


@st.cache_data(ttl=300, show_spinner=False)
def fetch_open_meteo(lat: float, lon: float) -> Tuple[bool, Dict[str, Any]]:
    url = (
        f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
        "&current=relative_humidity_2m,precipitation,cloud_cover,surface_pressure,wind_gusts_10m"
        "&hourly=precipitation_probability,surface_pressure&forecast_days=1"
    )
    try:
        resp = requests.get(url, timeout=4.5)
        resp.raise_for_status()
        data = resp.json()
        curr = data.get("current", {})
        hourly = data.get("hourly", {})
        precip_probs = hourly.get("precipitation_probability", [25])
        pressures = hourly.get("surface_pressure", [1013.0, 1013.0])
        p_drop = round(float(pressures[0] - pressures[min(3, len(pressures) - 1)]), 2)
        extracted = {
            "precip_prob": float(precip_probs[0] if precip_probs else 25.0),
            "pressure_drop": max(-6.0, min(8.0, p_drop)),
            "humidity_850": float(curr.get("relative_humidity_2m", 65.0)),
            "wind_gusts": float(curr.get("wind_gusts_10m", 20.0)),
            "cloud_cover": float(curr.get("cloud_cover", 45.0)),
        }
        return True, {"source": "Open-Meteo Live API", "raw": curr, "features": extracted}
    except Exception as exc:
        return False, {"error": str(exc)}

def _call_openai_compat(url: str, api_key: str, model: str, payload_json: str) -> str:
    clean_key = (api_key or "").strip()
    if not clean_key:
        return ""
    try:
        resp = requests.post(
            url,
            headers={
                "Authorization": f"Bearer {clean_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": model,
                "temperature": 0.6,
                "max_tokens": 140,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "Explain probability numbers like talking to a smart 5-year-old. "
                            "Use 2-3 short sentences, zero jargon, no math formulas, and keep "
                            "the exact starting and final percentages accurate to the input."
                        ),
                    },
                    {
                        "role": "user",
                        "content": payload_json,
                    },
                ],
            },
            timeout=6.0,
        )
        resp.raise_for_status()
        data = resp.json()
        choices = data.get("choices") or []
        if choices:
            return (choices[0].get("message", {}).get("content") or "").strip()
    except Exception:
        return ""
    return ""

def answer_general_eli5(
    question: str,
    gemini_key: str = "",
    groq_key: str = "",
) -> Tuple[str, str]:
    clean_q = (question or "").strip()
    if not clean_q:
        return "Ask any general question and I will explain it in simple, kid-friendly words.", "LOCAL ELI5"

    prompt_json = json.dumps({"general_question": clean_q})
    gemini_text = _call_openai_compat(
        "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        gemini_key,
        "gemini-3.1-flash-lite",
        prompt_json,
    )
    if gemini_text:
        return gemini_text, "GEMINI FLASH-LITE ELI5"

    groq_text = _call_openai_compat(
        "https://api.groq.com/openai/v1/chat/completions",
        groq_key,
        "openai/gpt-oss-120b",
        prompt_json,
    )
    if groq_text:
        return groq_text, "GROQ BACKUP ELI5"

    return (
        f"Here is a simple take on \"{clean_q}\": break the big idea into one small picture at a time, "
        "check what happens first, and see what changes next."
    ), "LOCAL ELI5"
def explain_like_five(
    question: str,
    entity: str,
    final_p: float,
    base_p: float,
    contributions: List[Dict[str, Any]],
    synergy_label: str,
    synergy_delta_pct: float,
    gemini_key: str = "",
    groq_key: str = "",
) -> Tuple[str, str]:
    top_items = sorted(contributions, key=lambda x: abs(x["delta_pct"]), reverse=True)[:3]
    summary_payload = json.dumps(
        {
            "question": question,
            "target": entity,
            "starting_chance_pct": round(base_p, 1),
            "final_chance_pct": round(final_p, 1),
            "top_clues": [
                {
                    "clue": c["name"],
                    "value": f"{c['raw_value']} {c['unit']}",
                    "change_pct": round(c["delta_pct"], 1),
                }
                for c in top_items
            ],
            "team_up_clue": {
                "name": synergy_label,
                "change_pct": round(synergy_delta_pct, 1),
            },
        }
    )

    gemini_text = _call_openai_compat(
        "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        gemini_key,
        "gemini-3.1-flash-lite",
        summary_payload,
    )
    if gemini_text:
        return gemini_text, "GEMINI FLASH-LITE ELI5"

    groq_text = _call_openai_compat(
        "https://api.groq.com/openai/v1/chat/completions",
        groq_key,
        "openai/gpt-oss-120b",
        summary_payload,
    )
    if groq_text:
        return groq_text, "GROQ BACKUP ELI5"

    strongest = top_items[0] if top_items else None
    clue_line = ""
    if strongest:
        direction = "pushed the chance up" if strongest["delta_pct"] >= 0 else "pulled the chance down"
        clue_line = f" The biggest clue was {strongest['name']}, which {direction}."
    team_line = ""
    if abs(synergy_delta_pct) >= 1.0:
        team_line = " Two clues also teamed up to give an extra boost." if synergy_delta_pct > 0 else " Two clues teamed up to hold things back."

    fallback_text = (
        f"Imagine we start at {base_p:.0f} out of 100 on a fairness dial for {entity}.{clue_line}{team_line} "
        f"Put together, the score lands at {final_p:.0f} out of 100."
    )
    return fallback_text, "LOCAL ELI5"
    
def get_domain_telemetry(
    domain_key: str,
    entity: str,
    api_keys: Dict[str, str],
    seed_offset: int = 0,
) -> Dict[str, Any]:
    rng = random.Random(f"{domain_key}:{entity}:{seed_offset}")

    if domain_key == "weather":
        lat, lon = CITY_COORDS.get(entity, (50.1109, 8.6821))
        ok, payload = fetch_open_meteo(lat, lon)
        if ok and "features" in payload:
            return {
                "is_live": True,
                "source_badge": "LIVE • Open-Meteo",
                "values": payload["features"],
                "raw_json": {
                    "provider": "Open-Meteo Atmospheric Forecast API",
                    "entity": entity,
                    "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                    "telemetry": payload.get("raw", {}),
                },
            }
        vals = {
            "precip_prob": float(rng.randint(15, 75)),
            "pressure_drop": round(rng.uniform(-2.0, 4.5), 2),
            "humidity_850": float(rng.randint(45, 92)),
            "wind_gusts": float(rng.randint(12, 52)),
            "cloud_cover": float(rng.randint(20, 95)),
        }
        return {
            "is_live": False,
            "source_badge": "SANDBOX • Open-Meteo Fallback",
            "values": vals,
            "raw_json": {
                "provider": "Open-Meteo Fallback Schema",
                "entity": entity,
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                "extracted_signals": vals,
            },
        }

    if domain_key == "traffic":
        city_key = (
            "Bengaluru, IN (12.97°N, 77.59°E)"
            if "Bengaluru" in entity
            else "Frankfurt am Main, DE (50.11°N, 8.68°E)"
        )
        lat, lon = CITY_COORDS[city_key]
        ok, meteo = fetch_open_meteo(lat, lon)
        rain_mm = 0.0
        if ok:
            rain_mm = float(meteo["raw"].get("precipitation", 0.0))

        tomtom_key = api_keys.get("tomtom", "").strip()
        if tomtom_key:
            try:
                tt_url = (
                    "https://api.tomtom.com/traffic/services/4/flowSegmentData/absolute/10/json"
                    f"?point={lat},{lon}&key={tomtom_key}"
                )
                r = requests.get(tt_url, timeout=4.0)
                if r.status_code == 200:
                    flow = r.json().get("flowSegmentData", {})
                    cur_spd = float(flow.get("currentSpeed", 38))
                    ff_spd = max(1.0, float(flow.get("freeFlowSpeed", 65)))
                    ratio = round(min(100.0, (cur_spd / ff_spd) * 100.0), 1)
                    vals = {
                        "speed_ratio": ratio,
                        "active_incidents": float(rng.randint(1, 4)),
                        "rain_intensity": rain_mm,
                        "peak_hour_load": round(rng.uniform(0.55, 0.92), 2),
                        "transit_alt": float(rng.choice([65, 75, 85, 90])),
                    }
                    return {
                        "is_live": True,
                        "source_badge": "LIVE • TomTom + Open-Meteo",
                        "values": vals,
                        "raw_json": {
                            "provider": "TomTom FlowSegment + Open-Meteo",
                            "entity": entity,
                            "flowSegmentData": flow,
                            "open_meteo_precip_mm": rain_mm,
                        },
                    }
            except Exception:
                pass

        vals = {
            "speed_ratio": round(rng.uniform(36.0, 74.0), 1),
            "active_incidents": float(rng.randint(1, 5)),
            "rain_intensity": rain_mm if ok else round(rng.uniform(0.0, 9.5), 1),
            "peak_hour_load": round(rng.uniform(0.50, 0.95), 2),
            "transit_alt": float(rng.choice([60, 70, 80, 90])),
        }
        return {
            "is_live": ok,
            "source_badge": "HYBRID • Open-Meteo Rain + TomTom Schema" if ok else "SANDBOX • TomTom Schema",
            "values": vals,
            "raw_json": {
                "provider": "TomTom Traffic API + Open-Meteo Cross-Feed",
                "corridor": entity,
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                "extracted_signals": vals,
            },
        }

    if domain_key == "football":
        vals = {
            "opta_power_diff": round(rng.uniform(-6.5, 9.5), 1),
            "xg_diff_5g": round(rng.uniform(-0.45, 0.95), 2),
            "bundesliga_ppda": round(rng.uniform(-0.35, 0.75), 2),
            "squad_fitness": float(rng.randint(76, 98)),
            "pitch_wind_penalty": round(rng.uniform(8.0, 36.0), 1),
        }
        return {
            "is_live": bool(api_keys.get("football", "").strip()),
            "source_badge": "SANDBOX • Opta MA1 + Bundesliga Match Facts",
            "values": vals,
            "raw_json": {
                "feed": "Opta MA1_Detailed + Bundesliga Match Facts",
                "fixture": entity,
                "next_fixture_status": "SCHEDULED",
                "opta_contestant_metrics": {
                    "power_rating_delta": vals["opta_power_diff"],
                    "rolling_5_match_npxg_diff": vals["xg_diff_5g"],
                    "bundesliga_pressing_index": vals["bundesliga_ppda"],
                    "squad_availability_pct": vals["squad_fitness"],
                },
            },
        }

    if domain_key == "aviation":
        vals = {
            "inbound_delay": float(rng.choice([0, 6, 14, 24, 38, 52])),
            "groundspeed_delta": float(rng.choice([-25, -10, 10, 28, 45])),
            "hub_congestion": float(rng.randint(30, 88)),
            "dest_crosswind": float(rng.randint(5, 28)),
            "buffer_margin": float(rng.choice([10, 15, 20, 25, 30])),
        }
        return {
            "is_live": bool(api_keys.get("fr24", "").strip()),
            "source_badge": "SANDBOX • Flightradar24 ADS-B Schema",
            "values": vals,
            "raw_json": {
                "feed": "Flightradar24 Explorer Telemetry",
                "flight": entity,
                "adsb_telemetry": vals,
            },
        }

    ticker = entity.split(" ")[0]
    finnhub_key = api_keys.get("finnhub", "").strip()
    if finnhub_key and "." not in ticker:
        try:
            r = requests.get(
                f"https://finnhub.io/api/v1/quote?symbol={ticker}&token={finnhub_key}",
                timeout=4.0,
            )
            if r.status_code == 200:
                q = r.json()
                dp = float(q.get("dp", 0.0))
                vals = {
                    "intraday_return": max(-5.0, min(5.0, round(dp, 2))),
                    "rel_volume": round(rng.uniform(0.85, 2.35), 2),
                    "vwap_spread": round(max(-3.0, min(3.0, dp * 0.55)), 2),
                    "sector_breadth": round(rng.uniform(-1.2, 1.6), 2),
                    "volatility_iv": float(rng.randint(18, 42)),
                }
                return {
                    "is_live": True,
                    "source_badge": "LIVE • Finnhub Market API",
                    "values": vals,
                    "raw_json": {"provider": "Finnhub Quote API", "symbol": ticker, "quote": q},
                }
        except Exception:
            pass

    vals = {
        "intraday_return": round(rng.uniform(-2.2, 2.9), 2),
        "rel_volume": round(rng.uniform(0.75, 2.45), 2),
        "vwap_spread": round(rng.uniform(-1.4, 1.8), 2),
        "sector_breadth": round(rng.uniform(-1.3, 1.7), 2),
        "volatility_iv": float(rng.randint(16, 44)),
    }
    return {
        "is_live": False,
        "source_badge": "SANDBOX • Twelve Data / Finnhub Schema",
        "values": vals,
        "raw_json": {
            "provider": "Twelve Data / Finnhub Intraday Schema",
            "symbol": ticker,
            "telemetry": vals,
        },
    }


DOMAIN_KEYWORDS = {
    "football": [
        "goal", "match", "win", "bundesliga", "frankfurt", "bayern", "freiburg",
        "xg", "press", "team", "football", "soccer", "clean sheet", "score",
    ],
    "aviation": [
        "flight", "plane", "land", "airport", "delay", "airbus", "boeing",
        "lufthansa", "runway", "holding", "lh", "ba", "ai", "turbulence",
    ],
    "weather": [
        "rain", "storm", "wind", "weather", "temperature", "humidity",
        "pressure", "cloud", "forecast",
    ],
    "traffic": [
        "traffic", "commute", "road", "highway", "jam", "drive", "minutes",
        "congestion", "corridor", "metro",
    ],
    "stocks": [
        "stock", "share", "market", "close", "nvda", "sap", "airbus", "infy",
        "volume", "vwap", "price", "bull", "bear",
    ],
}


def route_custom_question(
    question: str,
    domains_meta: Dict[str, Any],
    current_domain: str,
    current_entity: str,
) -> Tuple[str, str, str]:
    clean_q = (question or "").strip()
    lower_q = clean_q.lower()

    for dom_key, dom_info in domains_meta.items():
        for ent in dom_info.get("entities", []):
            if ent.lower() in lower_q:
                return "domain", dom_key, ent

    best_dom = ""
    best_hits = 0
    for dom_key, words in DOMAIN_KEYWORDS.items():
        if dom_key not in domains_meta:
            continue
        hits = sum(1 for w in words if w in lower_q)
        if hits > best_hits:
            best_hits = hits
            best_dom = dom_key

    if best_hits >= 1 and best_dom:
        entities = domains_meta[best_dom].get("entities", [])
        chosen_ent = (
            current_entity
            if current_domain == best_dom and current_entity in entities
            else (entities[0] if entities else current_entity)
        )
        return "domain", best_dom, chosen_ent

    return "general", current_domain, current_entity

CALIBRATION_BANK: List[Dict[str, Any]] = [
    {
        "q": "Is a tomato classified as a fruit?",
        "ai_conf": 84,
        "verdict": "Yes (Botanically)",
        "clues": [
            ("+38%", "Botanical ovary/seed definition"),
            ("+12%", "Plant taxonomy consensus"),
            ("-16%", "Culinary / legal tax classification ambiguity"),
        ],
        "note": "The model stops short of 99% because culinary and statutory contexts classify it as a vegetable.",
    },
    {
        "q": "Will a dropped/pushed slice of buttered toast land butter-side down?",
        "ai_conf": 63,
        "verdict": "Slightly Likely",
        "clues": [
            ("+21%", "Standard table height (~75 cm) allows only half-rotation"),
            ("-8%", "Higher initial horizontal push increases spin rate"),
        ],
        "note": "Physics of rotational torque from table height favors butter-down (~62%), not because of butter weight.",
    },
    {
        "q": "Will flipping a fair coin 10 times produce at least one streak of 3 identical results in a row?",
        "ai_conf": 82,
        "verdict": "Yes (82.6% Exact)",
        "clues": [
            ("+33%", "Combinatorial Markov state transition math (846 / 1024 sequences)"),
            ("-1%", "Subtle wording check on 'fair coin' assumption"),
        ],
        "note": "Humans underestimate streak frequency—over 4 out of 5 random 10-flip sequences contain a 3-streak.",
    },
    {
        "q": "Does hot water freeze faster than cold water under identical conditions (Mpemba effect)?",
        "ai_conf": 34,
        "verdict": "Uncertain / Rare",
        "clues": [
            ("+18%", "Evaporation mass loss & convection currents in specific setups"),
            ("-26%", "Higher thermal energy delta requires longer heat extraction"),
            ("-8%", "High sensitivity to container geometry & nucleation sites"),
        ],
        "note": "Because experimental reproducibility is hotly debated, the model assigns a cautious 34%.",
    },
    {
        "q": "Are humans more closely related to fungi than fungi are to plants?",
        "ai_conf": 76,
        "verdict": "Yes (Opisthokonta)",
        "clues": [
            ("+31%", "Shared Opisthokonta ancestry & molecular clock markers"),
            ("-5%", "Intuitive morphology misleads casual readers"),
        ],
        "note": "Animals and fungi diverged after splitting from the lineage that led to green plants.",
    },
    {
        "q": "Do share buybacks consistently push a company's stock price higher over the next 6 months?",
        "ai_conf": 54,
        "verdict": "Slight Tilt / Context-Dependent",
        "clues": [
            ("+14%", "Reduces share count & signals management confidence"),
            ("-10%", "Debt-funded buybacks in slowing sectors can underperform"),
        ],
        "note": "Buybacks support EPS mechanically, yet macro rates and earnings growth still dominate medium-term price.",
    },
    {
        "q": "In a stock with a 50-day moving average above its 200-day moving average, is momentum more likely positive?",
        "ai_conf": 61,
        "verdict": "Moderately Likely",
        "clues": [
            ("+16%", "Trend-following persistence in medium-term regimes"),
            ("-5%", "Lagging indicator risk after sharp late-cycle rallies"),
        ],
        "note": "Moving-average alignment captures existing trend structure but lags sudden reversals.",
    },
    {
        "q": "Does a high-turnout election reliably favor the opposition challenger over the incumbent?",
        "ai_conf": 52,
        "verdict": "Near Toss-Up",
        "clues": [
            ("+11%", "Anti-incumbent wave potential when dissatisfaction is high"),
            ("-9%", "High turnout also mobilizes loyal party bases and regional machines"),
        ],
        "note": "Higher turnout shifts composition rather than automatically handing victory to one side.",
    },
    {
        "q": "In parliamentary or coalition systems, does the largest single party form the government most of the time?",
        "ai_conf": 74,
        "verdict": "Usually Yes",
        "clues": [
            ("+29%", "Plurality seat leverage & coalition-building initiative"),
            ("-5%", "Minority blocs can unite to form an alternative majority"),
        ],
        "note": "Coming in first gives major negotiation leverage, though fragmented parliaments occasionally produce surprises.",
    },
    {
        "q": "Do opinion polls within 2 weeks of an election stay within a 3-point margin of error of the final vote?",
        "ai_conf": 68,
        "verdict": "Moderately Likely",
        "clues": [
            ("+23%", "Late-stage sample convergence & weighting adjustments"),
            ("-5%", "Late undecided swings & turnout model misses still happen"),
        ],
        "note": "Final-fortnight polls are solid anchors, but correlated polling errors remain a real tail risk.",
    },
    {
        "q": "When a government passes a major fiscal stimulus bill, does economic growth accelerate within 2 quarters?",
        "ai_conf": 64,
        "verdict": "Likely",
        "clues": [
            ("+20%", "Direct demand injection & household/business cash flows"),
            ("-6%", "Implementation lags, tax offsets, or central bank tightening drag"),
        ],
        "note": "Fiscal impulses lift activity noticeably when slack exists, though lags vary across countries.",
    },
    {
        "q": "Is a sitting head of government more likely to win re-election during periods of falling inflation?",
        "ai_conf": 67,
        "verdict": "Likely",
        "clues": [
            ("+24%", "Easing cost-of-living pressure improves voter sentiment"),
            ("-7%", "Price levels stay high even when inflation rate slows"),
        ],
        "note": "Disinflation helps, though voters judge cumulative price pain and broader economic conditions too.",
    },
]


if "active_domain" not in st.session_state:
    st.session_state.active_domain = "football"
if "active_entity" not in st.session_state:
    st.session_state.active_entity = DOMAINS["football"]["entities"][0]
if "active_question" not in st.session_state:
    st.session_state.active_question = DOMAINS["football"]["presets"][0]
if "fetch_nonce" not in st.session_state:
    st.session_state.fetch_nonce = 0
if "telemetry_bundle" not in st.session_state:
    st.session_state.telemetry_bundle = None
if "slider_overrides" not in st.session_state:
    st.session_state.slider_overrides = {}
if "game_round" not in st.session_state:
    st.session_state.game_round = 1
if "game_questions" not in st.session_state:
    st.session_state.game_questions = random.sample(CALIBRATION_BANK, 5)
if "game_submitted" not in st.session_state:
    st.session_state.game_submitted = False


def load_domain_state(domain_key: str, entity: str, question: str, refresh_nonce: int = 0) -> None:
    st.session_state.active_domain = domain_key
    st.session_state.active_entity = entity
    st.session_state.active_question = question
    api_keys = {
        "football": st.session_state.get("key_football", ""),
        "fr24": st.session_state.get("key_fr24", ""),
        "tomtom": st.session_state.get("key_tomtom", ""),
        "finnhub": st.session_state.get("key_finnhub", ""),
    }
    bundle = get_domain_telemetry(domain_key, entity, api_keys, seed_offset=refresh_nonce)
    st.session_state.telemetry_bundle = bundle
    st.session_state.slider_overrides = dict(bundle["values"])
    for k, v in bundle["values"].items():
        st.session_state[f"slider_{domain_key}_{k}"] = float(v)


if st.session_state.telemetry_bundle is None:
    load_domain_state(
        st.session_state.active_domain,
        st.session_state.active_entity,
        st.session_state.active_question,
    )


with st.sidebar:
    st.header("API & Exhibit Config")
    st.caption(
        "Open-Meteo runs live automatically without an API key. Add optional developer keys "
        "below to upgrade sandbox feeds to live endpoints."
    )
    st.text_input("TomTom Traffic API Key", type="password", key="key_tomtom")
    st.text_input("Finnhub / Market API Key", type="password", key="key_finnhub")
    st.text_input("Football-Data / Opta Token", type="password", key="key_football")
    st.text_input("Flightradar24 Explorer Token", type="password", key="key_fr24")
    st.text_input("Gemini API Key (Primary ELI5)", type="password", key="key_gemini")
    st.text_input("Groq API Key (Backup ELI5)", type="password", key="key_groq")
    st.divider()
    if st.button("Reset Exhibit to Default Demo", use_container_width=True):
        st.session_state.fetch_nonce = 0
        load_domain_state(
            "football",
            DOMAINS["football"]["entities"][0],
            DOMAINS["football"]["presets"][0],
            refresh_nonce=0,
        )
        st.session_state.game_questions = random.sample(CALIBRATION_BANK, 5)
        st.session_state.game_submitted = False
        st.rerun()


st.markdown('<div class="hero-badge">EXPLAINABLE AI EXHIBIT • GLASS-BOX NEURAL ENGINE</div>', unsafe_allow_html=True)
st.title("Transparent Neural Probability & Attribution Explorer")
st.caption(
    "Instead of a black-box guess, a 2-layer neural network with non-linear feature interactions "
    "computes calibrated probability while Path-Integrated Gradients reveal how each live API signal shifts confidence."
)

status_cols = st.columns(5)
for idx, (d_key, d_meta) in enumerate(DOMAINS.items()):
    with status_cols[idx]:
        is_active = d_key == st.session_state.active_domain
        live_flag = (
            d_key == "weather"
            or (d_key == "traffic" and bool(st.session_state.get("key_tomtom", "").strip()))
            or (d_key == "stocks" and bool(st.session_state.get("key_finnhub", "").strip()))
        )
        pill_cls = "status-pill-live" if live_flag else "status-pill-sim"
        pill_txt = "LIVE" if live_flag else "READY"
        border_accent = "**" if is_active else ""
        st.markdown(
            f'<span class="{pill_cls}">{pill_txt}</span> {border_accent}{d_meta["short"]}{border_accent}',
            unsafe_allow_html=True,
        )

st.markdown("---")

ctrl_c1, ctrl_c2, ctrl_c3 = st.columns([1.25, 1.35, 1.8])

with ctrl_c1:
    domain_keys = list(DOMAINS.keys())
    selected_domain = st.selectbox(
        "1. Select Data Domain",
        options=domain_keys,
        index=domain_keys.index(st.session_state.active_domain),
        format_func=lambda k: DOMAINS[k]["label"],
    )
    if selected_domain != st.session_state.active_domain:
        load_domain_state(
            selected_domain,
            DOMAINS[selected_domain]["entities"][0],
            DOMAINS[selected_domain]["presets"][0],
            refresh_nonce=st.session_state.fetch_nonce,
        )
        st.rerun()

with ctrl_c2:
    entities = DOMAINS[selected_domain]["entities"]
    current_ent = (
        st.session_state.active_entity
        if st.session_state.active_entity in entities
        else entities[0]
    )
    selected_entity = st.selectbox(
        "2. Target Fixture / Flight / City / Asset",
        options=entities,
        index=entities.index(current_ent),
    )
    if selected_entity != st.session_state.active_entity:
        load_domain_state(
            selected_domain,
            selected_entity,
            st.session_state.active_question,
            refresh_nonce=st.session_state.fetch_nonce,
        )
        st.rerun()

with ctrl_c3:
    presets = DOMAINS[selected_domain]["presets"]
    preset_choice = st.selectbox(
        "3. Choose a Preset Question",
        options=presets,
        index=presets.index(st.session_state.active_question)
        if st.session_state.active_question in presets
        else 0,
    )
    if preset_choice != st.session_state.active_question and st.session_state.active_question in presets:
        st.session_state.active_question = preset_choice
        st.rerun()

custom_c1, custom_c2, custom_c3 = st.columns([3.4, 0.9, 0.9])
with custom_c1:
    custom_q = st.text_input(
        "Or Ask Your Own Question (auto-routes across the 5 APIs)",
        placeholder="e.g., Will Eintracht Frankfurt win their next game? / Will rain slow rush-hour traffic? / Will NVDA close higher?",
        label_visibility="collapsed",
    )
with custom_c2:
    if st.button("Ask Custom Question", use_container_width=True, type="primary"):
        clean_q = (custom_q or "").strip()
        if clean_q:
            st.session_state.fetch_nonce = st.session_state.get("fetch_nonce", 0) + 1
            route_kind, routed_domain, routed_entity = route_custom_question(
                clean_q,
                DOMAINS,
                st.session_state.active_domain,
                st.session_state.active_entity,
            )
            if route_kind == "domain":
                st.session_state.general_question_active = False
                load_domain_state(
                    routed_domain,
                    routed_entity,
                    clean_q,
                    refresh_nonce=st.session_state.fetch_nonce,
                )
            else:
                st.session_state.general_question_active = True
                st.session_state.general_question_text = clean_q
            st.rerun()
with custom_c3:
    if st.button("Pull Fresh Feed", use_container_width=True):
        st.session_state.fetch_nonce += 1
        load_domain_state(
            st.session_state.active_domain,
            st.session_state.active_entity,
            st.session_state.active_question,
            refresh_nonce=st.session_state.fetch_nonce,
        )
        st.rerun()


active_dom_meta = DOMAINS[st.session_state.active_domain]
bundle = st.session_state.telemetry_bundle
model = GlassBoxNeuralModel(st.session_state.active_domain)

st.markdown(f"#### Active Query: *“{st.session_state.active_question}”*")
st.caption(
    f"Target: **{st.session_state.active_entity}**  |  Feed: `{bundle['source_badge']}`"
)

left_col, right_col = st.columns([1.05, 1.35], gap="large")

with left_col:
    st.subheader("Live API Signals & 'What-If' Controls")
    st.caption(
        "Drag any slider below to simulate how the neural network recalculates probability and feature interactions."
    )

    ver = st.session_state.get("slider_version", 0)
    targets = st.session_state.get("live_slider_targets", {})

    current_inputs: Dict[str, float] = {}
    for feat in active_dom_meta["features"]:
        f_key = feat["key"]
        target_key = f"{st.session_state.active_domain}_{f_key}"
        live_val = float(targets.get(target_key, bundle.get("values", {}).get(f_key, feat["neutral"])))
        slider_state_key = f"slider_{target_key}_v{ver}"

        val = st.slider(
            f"{feat['name']} ({feat['unit']})",
            min_value=float(feat["min"]),
            max_value=float(feat["max"]),
            value=live_val,
            step=float(feat["step"]),
            key=slider_state_key,
            help=feat["desc"],
        )
        current_inputs[f_key] = float(val)

    btn_reset_col, btn_neutral_col = st.columns(2)
    with btn_reset_col:
        if st.button("Reset to Live API Values", use_container_width=True, key="howscore_btn_reset_live"):
            st.session_state.live_slider_targets = {
                f"{st.session_state.active_domain}_{feat['key']}": float(
                    bundle.get("values", {}).get(feat["key"], feat["neutral"])
                )
                for feat in active_dom_meta["features"]
            }
            st.session_state.slider_version = st.session_state.get("slider_version", 0) + 1
            st.rerun()
    with btn_neutral_col:
        if st.button("Set All to Neutral Baseline", use_container_width=True, key="howscore_btn_reset_neutral"):
            st.session_state.live_slider_targets = {
                f"{st.session_state.active_domain}_{feat['key']}": float(feat["neutral"])
                for feat in active_dom_meta["features"]
            }
            st.session_state.slider_version = st.session_state.get("slider_version", 0) + 1
            st.rerun()

    with st.expander("Inspect Raw API Payload (JSON)", expanded=False):
        st.json(bundle["raw_json"])


explanation = model.predict_and_explain(current_inputs)
final_p = explanation["final_prob_pct"]
base_p = explanation["base_prob_pct"]
net_shift = final_p - base_p

with right_col:
    st.subheader("Neural Probability & Step-by-Step Attribution")

    if final_p >= 65.0:
        verdict_label = "HIGH CONFIDENCE • LIKELY YES"
        accent_color = "#22c55e"
    elif final_p <= 35.0:
        verdict_label = "HIGH CONFIDENCE • LIKELY NO"
        accent_color = "#ef4444"
    else:
        verdict_label = "CONTESTED / UNCERTAIN REGIME"
        accent_color = "#f59e0b"

    sorted_drivers = sorted(
        explanation["contributions"],
        key=lambda c: abs(c["delta_pct"]),
        reverse=True,
    )
    top_pos = next((c for c in sorted_drivers if c["delta_pct"] > 0.3), None)
    top_neg = next((c for c in sorted_drivers if c["delta_pct"] < -0.3), None)

    reason_parts = []
    if top_pos:
        reason_parts.append(
            f"**{top_pos['name']}** (`{top_pos['raw_value']} {top_pos['unit']}`) adds **{top_pos['delta_pct']:+.1f}%**"
        )
    if top_neg:
        reason_parts.append(
            f"**{top_neg['name']}** (`{top_neg['raw_value']} {top_neg['unit']}`) pulls **{top_neg['delta_pct']:+.1f}%**"
        )
    if abs(explanation["synergy_delta_pct"]) >= 0.4:
        reason_parts.append(
            f"hidden-layer synergy shifts **{explanation['synergy_delta_pct']:+.1f}%**"
        )
    summary_sentence = (
        "Starting from a neutral prior of "
        f"**{base_p:.1f}%**, "
        + (", while ".join(reason_parts) if reason_parts else "all signals sit near their neutral baseline")
        + "."
    )

    st.markdown(
        f"""
        <div class="kpi-card">
            <div style="font-size:0.8rem; font-weight:700; letter-spacing:0.05em; color:{accent_color};">
                {verdict_label}
            </div>
            <div class="kpi-number" style="color:{accent_color};">
                {final_p:.1f}%
                <span style="font-size:1rem; font-weight:500; color:#94a3b8;">
                    ({net_shift:+.1f}% vs. {base_p:.1f}% prior)
                </span>
            </div>
            <div style="font-size:0.92rem; color:#e2e8f0; margin-top:0.35rem;">
                {summary_sentence}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    eli5_cache_key = (
        st.session_state.active_domain,
        st.session_state.active_entity,
        round(final_p, 1),
    )
    eli5_cache = st.session_state.setdefault("eli5_cache", {})
    if eli5_cache_key not in eli5_cache:
        eli5_cache[eli5_cache_key] = explain_like_five(
            question=st.session_state.active_question,
            entity=st.session_state.active_entity,
            final_p=final_p,
            base_p=base_p,
            contributions=explanation["contributions"],
            synergy_label=explanation["synergy_label"],
            synergy_delta_pct=explanation["synergy_delta_pct"],
            gemini_key=st.session_state.get("key_gemini") or os.getenv("GEMINI_API_KEY", ""),
            groq_key=st.session_state.get("key_groq") or os.getenv("GROQ_API_KEY", ""),
        )
    eli5_text, eli5_tag = eli5_cache[eli5_cache_key]
    st.info(f"**{eli5_tag}:** {eli5_text}")
    labels = ["Base Prior"]
    measures = ["absolute"]
    values = [round(base_p, 2)]
    text_labels = [f"{base_p:.1f}%"]

    for item in explanation["contributions"]:
        d = round(item["delta_pct"], 2)
        labels.append(item["name"])
        measures.append("relative")
        values.append(d)
        text_labels.append(f"{d:+.1f}%")

    syn_d = round(explanation["synergy_delta_pct"], 2)
    labels.append("Hidden Synergy")
    measures.append("relative")
    values.append(syn_d)
    text_labels.append(f"{syn_d:+.1f}%")

    labels.append("Final Neural Prob")
    measures.append("total")
    values.append(round(final_p, 2))
    text_labels.append(f"{final_p:.1f}%")

    fig_wf = go.Figure(
        go.Waterfall(
            name="Attribution",
            orientation="v",
            measure=measures,
            x=labels,
            textposition="outside",
            text=text_labels,
            y=values,
            connector={"line": {"color": "rgba(148, 163, 184, 0.35)", "width": 1.2}},
            increasing={"marker": {"color": "#22c55e"}},
            decreasing={"marker": {"color": "#ef4444"}},
            totals={"marker": {"color": "#38bdf8"}},
        )
    )
    fig_wf.update_layout(
        title="How Each Factor Shifted the Neural Network's Confidence",
        yaxis_title="Probability (%)",
        yaxis=dict(range=[0, 112]),
        height=350,
        margin=dict(l=20, r=20, t=45, b=20),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(15,23,42,0.45)",
        font=dict(color="#e2e8f0", size=12),
        showlegend=False,
    )
    st.plotly_chart(fig_wf, use_container_width=True)

    with st.expander("Non-Linear Sensitivity Curve ('What Moves the Needle')", expanded=True):
        feat_map = {f["key"]: f["name"] for f in active_dom_meta["features"]}
        inspect_key = st.selectbox(
            "Select a factor to plot how probability bends non-linearly across its range:",
            options=list(feat_map.keys()),
            format_func=lambda k: feat_map[k],
        )
        pdp_df = model.sensitivity_curve(current_inputs, inspect_key)
        x_col_name = pdp_df.columns[0]
        cur_x = current_inputs[inspect_key]

        fig_pdp = go.Figure()
        fig_pdp.add_trace(
            go.Scatter(
                x=pdp_df[x_col_name],
                y=pdp_df["Predicted Probability (%)"],
                mode="lines",
                line=dict(color="#38bdf8", width=3),
                name="Neural Response Curve",
            )
        )
        fig_pdp.add_trace(
            go.Scatter(
                x=[cur_x],
                y=[final_p],
                mode="markers+text",
                marker=dict(color="#f59e0b", size=11),
                text=[f"Current ({final_p:.1f}%)"],
                textposition="top center",
                name="Current Input",
            )
        )
        fig_pdp.update_layout(
            xaxis_title=x_col_name,
            yaxis_title="Predicted Prob (%)",
            yaxis=dict(range=[0, 102]),
            height=230,
            margin=dict(l=20, r=20, t=15, b=20),
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(15,23,42,0.45)",
            font=dict(color="#e2e8f0", size=11),
            showlegend=False,
        )
        st.plotly_chart(fig_pdp, use_container_width=True)


st.markdown("---")
g_head_c1, g_head_c2 = st.columns([3.4, 1.0])
with g_head_c1:
    st.subheader("Calibration Challenge: Can You Match the AI Model's Confidence?")
    st.caption(
        "Guess the exact confidence percentage (0% = Impossible, 100% = Certain) our glass-box model assigns "
        "to 5 questions—then reveal its hidden reasoning."
    )
with g_head_c2:
    if st.button("New 5-Question Set", use_container_width=True):
        st.session_state.game_round += 1
        st.session_state.game_questions = random.sample(CALIBRATION_BANK, 5)
        st.session_state.game_submitted = False
        for i in range(5):
            st.session_state[f"game_guess_{st.session_state.game_round}_{i}"] = 50
        st.rerun()

game_qs = st.session_state.game_questions
rnd = st.session_state.game_round

user_guesses: List[int] = []
for idx, item in enumerate(game_qs):
    g_key = f"game_guess_{rnd}_{idx}"
    if g_key not in st.session_state:
        st.session_state[g_key] = 50

    st.markdown(f"**Q{idx + 1}. {item['q']}**")
    guess = st.slider(
        f"Your Confidence Estimate for Q{idx + 1} (%)",
        min_value=0,
        max_value=100,
        step=1,
        key=g_key,
        disabled=st.session_state.game_submitted,
    )
    user_guesses.append(int(guess))

    if st.session_state.game_submitted:
        ai_c = int(item["ai_conf"])
        diff = abs(guess - ai_c)
        badge_color = "#22c55e" if diff <= 10 else ("#f59e0b" if diff <= 22 else "#ef4444")
        clue_str = "  |  ".join([f"`{delta}` {txt}" for delta, txt in item["clues"]])
        st.markdown(
            f"""
            <div class="game-card">
                <span style="font-weight:700; color:{badge_color};">
                    Your Guess: {guess}% &nbsp;•&nbsp; AI Confidence: {ai_c}% ({item['verdict']}) &nbsp;•&nbsp; Off by {diff}%
                </span><br/>
                <span style="font-size:0.86rem; color:#cbd5e1;">
                    <strong>Glass-Box Evidence:</strong> {clue_str}
                </span><br/>
                <span style="font-size:0.84rem; color:#94a3b8;">
                    {item['note']}
                </span>
            </div>
            """,
            unsafe_allow_html=True,
        )

if not st.session_state.game_submitted:
    if st.button("Lock In My 5 Predictions & Reveal AI Reasoning", type="primary"):
        st.session_state.game_submitted = True
        st.rerun()
else:
    errors = [abs(u - q["ai_conf"]) for u, q in zip(user_guesses, game_qs)]
    avg_err = sum(errors) / len(errors)
    cal_score = max(0.0, round(100.0 - avg_err, 1))

    if cal_score >= 88.0:
        rank = "Superforecaster — Razor-Sharp Calibration"
    elif cal_score >= 75.0:
        rank = "Well-Calibrated Mind — Close to the Model"
    elif cal_score >= 60.0:
        rank = "Intuitive Guesser — Watch Out for Extreme Confidence"
    else:
        rank = "Wildcard — Human Intuition Diverged from Evidence Weights"

    st.success(
        f"**Final Calibration Score: {cal_score} / 100** (Average Error: ±{avg_err:.1f}%) — **{rank}**"
    )
