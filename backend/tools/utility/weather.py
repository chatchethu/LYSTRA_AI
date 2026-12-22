from urllib.parse import quote_plus
import httpx
from backend.tools import BaseTool, ToolPermissionLevel, ToolRiskLevel, ToolResult

class WeatherTool(BaseTool):
    name = "get_weather"
    description = "Get current weather information for a location"
    permission_level = ToolPermissionLevel.NETWORK
    risk_level = ToolRiskLevel.LOW
    
    def get_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "location": {"type": "string"},
                "units": {"type": "string", "default": "metric", "enum": ["metric", "imperial"]}
            },
            "required": ["location"]
        }
        
    async def execute(self, user_id, task_id, conversation_id, request_id, location: str, units: str = "metric") -> ToolResult:
        try:
            clean_location = (location or "").strip()
            if not clean_location:
                return ToolResult(success=False, data=None, error="Location must not be empty.")
            encoded_location = quote_plus(clean_location)
            # Using wttr.in for simple text-based JSON weather info
            url = f"https://wttr.in/{encoded_location}?format=j1"
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(url)
                if response.status_code != 200:
                    return ToolResult(success=False, data=None, error=f"Failed to fetch weather for {clean_location}")
                    
                data = response.json()
                current_conditions = data.get("current_condition") or []
                if not current_conditions:
                    return ToolResult(success=False, data=None, error=f"No weather data returned for {clean_location}")
                current = current_conditions[0] or {}
                temp = current.get("temp_C") if units == "metric" else current.get("temp_F")
                weather_descs = current.get("weatherDesc") or []
                desc = (weather_descs[0].get("value") if weather_descs and isinstance(weather_descs[0], dict) else "Unknown")
                
                return ToolResult(success=True, data={
                    "location": clean_location,
                    "temperature": temp,
                    "units": "C" if units == "metric" else "F",
                    "description": desc,
                    "raw_data": current
                })
        except Exception as e:
            return ToolResult(success=False, data=None, error=str(e))
