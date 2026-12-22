import os
import sys
import tempfile
import subprocess
import shutil
from typing import Optional
from uuid import UUID

from backend.tools.registry import BaseTool, ToolPermissionLevel, ToolRiskLevel, ToolResult

class CodeSandboxTool(BaseTool):
    name = "execute_code"
    description = "Execute generated Python code in a secure, isolated sandbox."
    permission_level = ToolPermissionLevel.EXECUTE
    risk_level = ToolRiskLevel.HIGH
    requires_approval = True
    
    def get_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "description": "Python code to execute."
                }
            },
            "required": ["code"]
        }

    async def execute(self, code: str, user_id: Optional[UUID] = None, **kwargs) -> ToolResult:
        """
        Fail-closed code execution tool.
        Host-level subprocess execution of untrusted code is disabled in production.
        Enable only when an isolated container/microVM sandbox (Docker with --network=none,
        --read-only, CPU/memory/PID limits, non-root) is explicitly configured.
        """
        if os.environ.get("ENABLE_DOCKER_SANDBOX", "").lower() != "true":
            return ToolResult(
                success=False,
                data=None,
                error=(
                    "Code execution is disabled because no isolated container sandbox is configured. "
                    "Do not execute untrusted code directly on the host."
                ),
            )

        import asyncio

        workspace_dir = tempfile.mkdtemp(prefix="lystra_sandbox_")
        script_path = os.path.join(workspace_dir, "main.py")
        try:
            with open(script_path, "w", encoding="utf-8") as f:
                f.write(code)

            def _run_in_docker():
                return subprocess.run(
                    [
                        "docker", "run", "--rm",
                        "--network=none",
                        "--read-only",
                        "--memory=128m",
                        "--cpus=0.5",
                        "--pids-limit=32",
                        "--user=65534:65534",
                        "--cap-drop=ALL",
                        "--security-opt=no-new-privileges",
                        "-v", f"{workspace_dir}:/workspace:ro",
                        "-w", "/workspace",
                        os.environ.get("SANDBOX_IMAGE", "python:3.11-alpine"),
                        "python", "-I", "/workspace/main.py",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=5.0,
                )

            proc = await asyncio.to_thread(_run_in_docker)
            output = proc.stdout
            if proc.stderr:
                output += f"\nSTDERR:\n{proc.stderr}"
            return ToolResult(success=proc.returncode == 0, data=output)
        except subprocess.TimeoutExpired:
            return ToolResult(success=False, data=None, error="Execution timed out.")
        except FileNotFoundError:
            return ToolResult(success=False, data=None, error="Docker runtime unavailable for sandboxed execution.")
        except Exception as e:
            return ToolResult(success=False, data=None, error=str(e))
        finally:
            shutil.rmtree(workspace_dir, ignore_errors=True)
