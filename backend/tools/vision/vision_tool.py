from pathlib import Path
import os
from backend.tools.registry import BaseTool, ToolPermissionLevel, ToolRiskLevel, ToolResult
from backend.multimodal.vision import VisionProcessor, VisionCapability

_MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB

class AnalyzeImageTool(BaseTool):
    name = "analyze_image"
    description = "Analyze, describe, or extract text from an image"
    permission_level = ToolPermissionLevel.READ
    risk_level = ToolRiskLevel.LOW

    def __init__(self, vision_processor: VisionProcessor):
        self.vision_processor = vision_processor

    def get_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "image_path": {"type": "string", "description": "Relative path inside the user's upload directory."},
                "capability": {"type": "string", "default": "describe"},
                "question": {"type": "string"},
            },
            "required": ["image_path"],
        }

    async def execute(self, user_id, task_id, conversation_id, request_id, image_path: str, capability: str = "describe", question: str = None) -> ToolResult:
        try:
            from uuid import UUID
            from backend.config import get_settings

            safe_uid = str(UUID(str(user_id)))
            upload_root = (Path(get_settings().UPLOAD_DIR) / safe_uid).resolve()
            candidate = (upload_root / image_path).resolve()
            if not candidate.is_relative_to(upload_root) or not candidate.is_file():
                return ToolResult(success=False, data=None, error="Invalid or unauthorized image path.")
            if candidate.stat().st_size > _MAX_IMAGE_BYTES:
                return ToolResult(success=False, data=None, error="Image exceeds maximum allowed size (10 MB).")

            image_data = candidate.read_bytes()
            cap_enum = VisionCapability(capability)
            result = await self.vision_processor.process(image_data, cap_enum, prompt=question)
            return ToolResult(success=True, data=result.dict())
        except Exception as e:
            return ToolResult(success=False, data=None, error=str(e))

class TakeScreenshotTool(BaseTool):
    name = "capture_screenshot"
    description = "Take a screenshot of a public HTTP/HTTPS URL"
    permission_level = ToolPermissionLevel.EXECUTE
    risk_level = ToolRiskLevel.MEDIUM

    def get_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Public HTTP/HTTPS URL to capture."},
            },
            "required": ["url"],
        }

    async def execute(self, user_id, task_id, conversation_id, request_id, url: str = None, region: dict = None) -> ToolResult:
        try:
            if not url:
                return ToolResult(
                    success=False,
                    data=None,
                    error="A public HTTP/HTTPS URL is required; host desktop screenshots are disabled.",
                )
            from backend.multimodal.computer_use import ComputerUseAgent
            async with ComputerUseAgent(headless=True) as agent:
                res = await agent.navigate(url)
                if not res.success:
                    return ToolResult(success=False, data=None, error=res.error)
                shot_res = await agent.take_screenshot()
                return ToolResult(success=shot_res.success, data={"screenshot_bytes": shot_res.screenshot}, error=shot_res.error)
        except Exception as e:
            return ToolResult(success=False, data=None, error=str(e))
