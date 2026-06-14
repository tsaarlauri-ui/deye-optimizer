#!/usr/bin/env python3
import requests
import hashlib
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

SOLARMAN_EMAIL    = os.environ["SOLARMAN_EMAIL"]
SOLARMAN_PASSWORD = os.environ["SOLARMAN_PASSWORD"]
INVERTER_SN       = "2304046844"
LAADIMINE_TUNNID  = 4
TARBIMINE_TUNNID  = 3
LAADIMINE_SOC     = 95
TARBIMINE_SOC     = 10
TALLINN_TZ        = ZoneInfo("Europe/Tallinn")
SOLARMAN_API      = "https://globalapi.solarmanpv.com"

def get_nordpool_prices():
    tomorrow = (datetime.now(TALLINN_TZ) + timedelta(days=1)).strftime("%Y-%m-%d")
    resp = requests.get(
        "https://dashboard.elering.ee/api/nps/price",
        params={"start": f"{tomorrow}T00:00:00+03:00", "end": f"{tomorrow}T23:59:59+03:00"},
        headers={"Accept": "application/json"},
        timeout=15
    )
    resp.raise_for_status()
    data = resp.json()
    prices = []
    for entry in data["data"]["ee"]:
        ts = datetime.fromtimestamp(entry["timestamp"], tz=TALLINN_TZ)
        prices.append({"hour": ts.hour, "price_mwh": entry["price"]})
    return sorted(prices, key=lambda x: x["hour"])

def analyze_prices(prices):
    sorted_asc  = sorted(prices, key=lambda x: x["price_mwh"])
    sorted_desc = sorted(prices, key=lambda x: x["price_mwh"], reverse=True)
    return {
        "charge_hours":    sorted([p["hour"] for p in sorted_asc[:LAADIMINE_TUNNID]]),
        "discharge_hours": sorted([p["hour"] for p in sorted_desc[:TARBIMINE_TUNNID]]),
        "avg_price": sum(p["price_mwh"] for p in prices) / len(prices),
        "min_price": min(p["price_mwh"] for p in prices),
        "max_price": max(p["price_mwh"] for p in prices),
        "prices": prices
    }

def solarman_login():
    password_md5 = hashlib.md5(SOLARMAN_PASSWORD.encode()).hexdigest()
    resp = requests.post(
        f"{SOLARMAN_API}/account/v1.0/token?language=en",
        json={"email": SOLARMAN_EMAIL, "password": password_md5},
        timeout=15
    )
    resp.raise_for_status()
    data = resp.json()
    if not data.get("success"):
        raise Exception(f"Solarman login ebaonnestus: {data.get('msg', data)}")
    return data["access_token"]

def get_device_id(token):
    resp = requests.post(
        f"{SOLARMAN_API}/device/v1.0/list?language=en",
        json={"page": 1, "size": 20},
        headers={"Authorization": f"Bearer {token}"},
        timeout=15
    )
    resp.raise_for_status()
    data = resp.json()
    for device in data.get("deviceListItems", []):
        if device.get("deviceSn") == INVERTER_SN:
            return device["deviceId"]
    raise Exception(f"Inverterit SN {INVERTER_SN} ei leitud")

def hours_to_timerange(hours):
    if not hours:
        return []
    ranges, start, prev = [], hours[0], hours[0]
    for h in hours[1:]:
        if h == prev + 1:
            prev = h
        else:
            ranges.append((start, prev + 1))
            start = prev = h
    ranges.append((start, prev + 1))
    return ranges

def set_time_of_use(token, device_id, charge_hours, discharge_hours):
    parameters = []
    for i, (s, e) in enumerate(hours_to_timerange(charge_hours)[:3], 1):
        parameters += [
            {"name": f"time_of_use_charge_start_time_{i}", "value": f"{s:02d}:00"},
            {"name": f"time_of_use_charge_end_time_{i}",   "value": f"{e:02d}:00"},
            {"name": f"time_of_use_charge_power_{i}",      "value": "100"},
            {"name": f"time_of_use_charge_soc_{i}",        "value": str(LAADIMINE_SOC)},
        ]
    for i, (s, e) in enumerate(hours_to_timerange(discharge_hours)[:3], 1):
        parameters += [
            {"name": f"time_of_use_discharge_start_time_{i}", "value": f"{s:02d}:00"},
            {"name": f"time_of_use_discharge_end_time_{i}",   "value": f"{e:02d}:00"},
            {"name": f"time_of_use_discharge_power_{i}",      "value": "100"},
            {"name": f"time_of_use_discharge_soc_{i}",        "value": str(TARBIMINE_SOC)},
        ]
    resp = requests.post(
        f"{SOLARMAN_API}/device/v1.0/control?language=en",
        json={"deviceId": device_id, "parameters": parameters},
        headers={"Authorization": f"Bearer {token}"},
        timeout=15
    )
    resp.raise_for_status()
    return resp.json()

def main():
    print("Tomban Nordpool EE hinnad...")
    prices   = get_nordpool_prices()
    analysis = analyze_prices(prices)
    prices_d = {p["hour"]: p["price_mwh"] for p in analysis["prices"]}
    print(f"Min: {analysis['min_price']:.0f} | Kesk: {analysis['avg_price']:.0f} | Max: {analysis['max_price']:.0f} EUR/MWh")
    print("Laadimine:", [f"{h:02d}:00" for h in analysis["charge_hours"]])
    print("Tarbimine:", [f"{h:02d}:00" for h in analysis["discharge_hours"]])
    print("Login Solarman...")
    token     = solarman_login()
    print("Otsin inverteri...")
    device_id = get_device_id(token)
    print(f"deviceId: {device_id}")
    print("Seadistan inverterit...")
    result = set_time_of_use(token, device_id, analysis["charge_hours"], analysis["discharge_hours"])
    if result.get("success"):
        print("Inverter edukalt seadistatud!")
    else:
        print(f"Viga: {result}")
        raise SystemExit(1)

if __name__ == "__main__":
    main()
