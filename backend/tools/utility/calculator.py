import ast
import operator
from backend.tools import BaseTool, ToolPermissionLevel, ToolRiskLevel, ToolResult

# Safe mathematical operations
_SAFE_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.BitXor: operator.xor,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}

_MAX_AST_NODES = 64
_MAX_EXPONENT = 1000
_MAX_ABS_RESULT = 10 ** 18


class CalculatorTool(BaseTool):
    name = "calculate"
    description = "Perform mathematical calculations safely"
    permission_level = ToolPermissionLevel.READ
    risk_level = ToolRiskLevel.LOW

    def get_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "expression": {"type": "string", "description": "Mathematical expression"}
            },
            "required": ["expression"]
        }

    def _eval(self, node):
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                raise TypeError(f"Unsupported constant type: {type(node.value).__name__}")
            return node.value
        elif isinstance(node, ast.BinOp):
            op_type = type(node.op)
            if op_type not in _SAFE_OPERATORS:
                raise TypeError(f"Unsupported operator: {op_type.__name__}")
            left = self._eval(node.left)
            right = self._eval(node.right)
            if op_type is ast.Pow:
                if abs(right) > _MAX_EXPONENT:
                    raise ValueError(f"Exponent exceeds maximum allowed magnitude ({_MAX_EXPONENT}).")
                if abs(left) > 10 ** 6 and abs(right) > 10:
                    raise ValueError("Exponentiation result would be too large.")
            if op_type is ast.BitXor and not (isinstance(left, int) and isinstance(right, int)):
                raise TypeError("Bitwise XOR requires integer operands.")
            value = _SAFE_OPERATORS[op_type](left, right)
            if isinstance(value, (int, float)) and abs(value) > _MAX_ABS_RESULT:
                raise ValueError("Calculation result exceeds safe bounds.")
            return value
        elif isinstance(node, ast.UnaryOp):
            op_type = type(node.op)
            if op_type not in _SAFE_OPERATORS:
                raise TypeError(f"Unsupported unary operator: {op_type.__name__}")
            return _SAFE_OPERATORS[op_type](self._eval(node.operand))
        else:
            raise TypeError(f"Unsupported mathematical operation: {type(node).__name__}")

    async def execute(self, user_id, task_id, conversation_id, request_id, expression: str) -> ToolResult:
        try:
            if not expression or len(expression) > 512:
                return ToolResult(success=False, data=None, error="Expression must be between 1 and 512 characters.")
            # Parse the expression safely
            parsed = ast.parse(expression, mode='eval')
            if sum(1 for _ in ast.walk(parsed)) > _MAX_AST_NODES:
                return ToolResult(success=False, data=None, error="Expression is too complex.")
            result = self._eval(parsed.body)
            return ToolResult(success=True, data={"result": result})
        except Exception as e:
            return ToolResult(success=False, data=None, error=f"Calculation error: {str(e)}")
