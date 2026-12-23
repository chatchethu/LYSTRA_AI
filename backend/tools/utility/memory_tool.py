import hashlib
from backend.tools import BaseTool, ToolPermissionLevel, ToolRiskLevel, ToolResult
from backend.llm.ollama_provider import OllamaProvider
from backend.llm.gateway import LLMGateway
from backend.lystra.memory.memory_manager import DBMemoryStorage
from backend.lystra.memory.schemas import MemoryObject, MemoryType, MemorySource, MemoryStatus


def _coerce_memory_type(category: str) -> MemoryType:
    raw = (category or "").strip().lower()
    mapping = {
        "fact": MemoryType.CONTEXT,
        "general": MemoryType.CONTEXT,
        "context": MemoryType.CONTEXT,
        "preference": MemoryType.PREFERENCE,
        "project": MemoryType.PROJECT,
        "task": MemoryType.RECURRING_TASK,
        "identity": MemoryType.IDENTITY,
        "name": MemoryType.IDENTITY_NAME,
    }
    if raw in mapping:
        return mapping[raw]
    try:
        return MemoryType(raw)
    except ValueError:
        return MemoryType.CONTEXT


class RememberTool(BaseTool):
    name = "remember"
    description = "Store important information in long-term memory"
    permission_level = ToolPermissionLevel.WRITE
    risk_level = ToolRiskLevel.LOW

    def get_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "content": {"type": "string"},
                "category": {"type": "string"},
                "importance": {"type": "number", "default": 0.5},
            },
            "required": ["content", "category"],
        }

    async def execute(self, user_id, task_id, conversation_id, request_id, content: str, category: str, importance: float = 0.5) -> ToolResult:
        clean_content = (content or "").strip()[:10000]
        if not clean_content:
            return ToolResult(success=False, data=None, error="Memory content cannot be empty")

        storage = DBMemoryStorage()
        provider = OllamaProvider()
        llm = LLMGateway(provider)
        try:
            embedding = await llm.embed(clean_content)
            key_hash = hashlib.sha256(clean_content.lower().encode("utf-8")).hexdigest()[:10]
            mem_obj = MemoryObject(
                user_id=str(user_id),
                type=_coerce_memory_type(category),
                key=f"tool_{key_hash}",
                value=clean_content,
                importance=max(0.0, min(1.0, float(importance))),
                confidence=1.0,
                source=MemorySource.MANUAL,
                status=MemoryStatus.ACTIVE,
                embedding=embedding,
            )
            similar = (
                await storage.find_similar_memory(
                    str(user_id),
                    embedding,
                    threshold=0.85,
                    memory_type=mem_obj.type.value,
                    exclude_manual=True,
                )
                if embedding
                else None
            )
            if similar and similar.id:
                similar.value = clean_content
                similar.embedding = embedding
                similar.importance = max(similar.importance, mem_obj.importance)
                similar.confidence = 1.0
                similar.source = MemorySource.MANUAL
                similar.status = MemoryStatus.UPDATED
                await storage.update_memory(similar)
                action = "updated"
            else:
                await storage.add_memory(mem_obj)
                action = "saved"
            return ToolResult(
                success=True,
                data={"status": action, "category": mem_obj.type.value, "content": clean_content},
            )
        except Exception as e:
            return ToolResult(success=False, data=None, error=str(e))
        finally:
            await provider.aclose()
            await storage.dispose()


class RecallTool(BaseTool):
    name = "recall"
    description = "Search long-term memory for relevant information"
    permission_level = ToolPermissionLevel.READ
    risk_level = ToolRiskLevel.LOW

    def get_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer", "default": 5},
            },
            "required": ["query"],
        }

    async def execute(self, user_id, task_id, conversation_id, request_id, query: str, limit: int = 5) -> ToolResult:
        clean_query = (query or "").strip()
        if not clean_query:
            return ToolResult(success=False, data=None, error="Query cannot be empty")

        storage = DBMemoryStorage()
        provider = OllamaProvider()
        llm = LLMGateway(provider)
        try:
            bounded_limit = max(1, min(int(limit), 20))
            query_embedding = await llm.embed(clean_query)
            matches = await storage.search_by_embedding(
                str(user_id), query_embedding, limit=bounded_limit, threshold=0.55
            )
            return ToolResult(
                success=True,
                data={
                    "results": [
                        {
                            "id": m.id,
                            "content": m.value,
                            "category": m.type.value if hasattr(m.type, "value") else str(m.type),
                            "importance": m.importance,
                            "confidence": m.confidence,
                            "status": m.status.value if hasattr(m.status, "value") else str(m.status),
                        }
                        for m in matches
                    ]
                },
            )
        except Exception as e:
            return ToolResult(success=False, data=None, error=str(e))
        finally:
            await provider.aclose()
            await storage.dispose()
