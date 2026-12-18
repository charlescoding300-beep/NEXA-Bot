from urllib.parse import quote

name = "weather"
aliases = ["w", "forecast"]
category = "tools"
description = "Weather for a city: .weather Lagos"
timeout = 25

CODES = {
    0: "Clear sky ☀️", 1: "Mostly clear 🌤", 2: "Partly cloudy ⛅", 3: "Overcast ☁️",
    45: "Fog 🌫", 48: "Fog 🌫", 51: "Light drizzle 🌦", 53: "Drizzle 🌦", 55: "Heavy drizzle 🌧",
    61: "Light rain 🌦", 63: "Rain 🌧", 65: "Heavy rain 🌧", 71: "Light snow 🌨", 73: "Snow 🌨", 75: "Heavy snow ❄️",
    80: "Rain showers 🌦", 81: "Rain showers 🌧", 82: "Heavy showers ⛈",
    95: "Thunderstorm ⛈", 96: "Thunderstorm, hail ⛈", 99: "Thunderstorm, hail ⛈",
}


async def run(ctx):
    city = ctx.text.strip()
    if not city:
        return await ctx.reply("𝚆𝙴𝙰𝚃𝙷𝙴𝚁", [f"Usage   : {ctx.prefix}weather <city>", f"Example : {ctx.prefix}weather Lagos"])
    try:
        geo = await ctx.net.fetch_json(
            ctx.http, f"https://geocoding-api.open-meteo.com/v1/search?name={quote(city)}&count=1&language=en&format=json",
            timeout=10, retries=2)
        found = geo.get("results") or []
        if not found:
            return await ctx.reply("𝚆𝙴𝙰𝚃𝙷𝙴𝚁", [f"Could not find a place called '{city}'."])
        p = found[0]
        data = await ctx.net.fetch_json(
            ctx.http,
            f"https://api.open-meteo.com/v1/forecast?latitude={p['latitude']}&longitude={p['longitude']}"
            "&current=temperature_2m,apparent_temperature,relative_humidity_2m,wind_speed_10m,weather_code&timezone=auto",
            timeout=10, retries=2)
        cur = data["current"]
    except Exception:
        return await ctx.reply("𝚆𝙴𝙰𝚃𝙷𝙴𝚁", ["The weather service did not answer. Try again in a moment."])
    place = ", ".join(x for x in (p.get("name"), p.get("admin1"), p.get("country")) if x)
    await ctx.reply("𝚆𝙴𝙰𝚃𝙷𝙴𝚁", [
        f"Place      : {place}",
        f"Now        : {CODES.get(cur.get('weather_code'), 'Unknown')}",
        f"Temp       : {cur['temperature_2m']}°C (feels {cur['apparent_temperature']}°C)",
        f"Humidity   : {cur['relative_humidity_2m']}%",
        f"Wind       : {cur['wind_speed_10m']} km/h",
    ])
