from __future__ import annotations

import ast
from collections import defaultdict, deque
from dataclasses import dataclass
from decimal import Decimal, ROUND_DOWN, ROUND_UP
import math
import operator
import re
from typing import Any, Callable

MAX_EXPRESSION_LENGTH = 1000
MAX_AST_NODES = 250
MAX_EXPONENT_ABS = 12.0
MAX_BASE_FOR_POWER = 1e6

_IDENTIFIER_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")

ROUNDING_MODES: frozenset[str] = frozenset(
    {
        "none",
        "round_0",
        "round_2",
        "round_3",
        "ceil",
        "floor",
        "roundup_0",
        "roundup_neg1",
        "roundup_neg2",
        "roundup_neg5",
    }
)

ALLOWED_OUTLINE_PARAMS: frozenset[str] = frozenset(
    {
        "gfa_sqm",
        "site_area_sqm",
        "footprint_sqm",
        "floors",
        "duration_months",
        "precon_months",
        "excavation_months",
        "substructure_months",
        "superstructure_months",
        "mep_months",
        "finishing_months",
        "workers_avg",
        "workers_peak",
        "facility_capacity_workers",
        "concrete_index_m3_per_m2",
        "rebar_kg_per_m3",
        "facility_tfa_sqm_per_worker",
        "facility_lt_offset_sqm",
        "target_prelim_pct",
        "project_value_idr",
        "budget_factor",
        "fx_usd_idr",
        "fx_jpy_idr",
        "fx_sgd_idr",
        "fx_eur_idr",
    }
)


class FormulaSyntaxError(ValueError):
    """Raised when a formula expression cannot be parsed or contains disallowed constructs."""


class FormulaEvaluationError(ValueError):
    """Raised when evaluating a formula fails (missing var, div-by-zero, cycle, overflow)."""


def _safe_if_else(cond: Any, true_val: Any, false_val: Any) -> float:
    return float(true_val) if bool(cond) else float(false_val)


def _safe_round(val: Any, ndigits: Any = 0) -> float:
    return float(round(float(val), int(ndigits)))


def _decimal_round_mode(val: Any, ndigits: Any, mode: str) -> float:
    num = float(val)
    if not math.isfinite(num):
        raise FormulaEvaluationError("Cannot round a non-finite number.")
    if num == 0.0:
        return 0.0
    digits = int(ndigits)
    if abs(digits) > 12:
        raise FormulaEvaluationError("Rounding digits out of supported range [-12, 12].")
    dec = Decimal(str(num))
    quant = Decimal(1).scaleb(-digits)
    return float(dec.quantize(quant, rounding=mode))


def _safe_roundup(val: Any, ndigits: Any = 0) -> float:
    """Excel-compatible ROUNDUP (away from zero), supporting negative ndigits (-1, -2, -5)."""
    return _decimal_round_mode(val, ndigits, ROUND_UP)


def _safe_rounddown(val: Any, ndigits: Any = 0) -> float:
    """Excel-compatible ROUNDDOWN (toward zero), supporting negative ndigits (-1, -2, -5)."""
    return _decimal_round_mode(val, ndigits, ROUND_DOWN)


def _safe_clamp(val: Any, low: Any, high: Any) -> float:
    lo = float(low)
    hi = float(high)
    if lo > hi:
        raise FormulaEvaluationError("clamp() lower bound cannot exceed upper bound.")
    return float(min(max(float(val), lo), hi))


def _safe_sqrt(val: Any) -> float:
    num = float(val)
    if num < 0:
        raise FormulaEvaluationError("Cannot compute sqrt of a negative number.")
    return math.sqrt(num)


def _safe_sum(*args: Any) -> float:
    if len(args) == 1 and isinstance(args[0], (list, tuple)):
        return float(sum(float(x) for x in args[0]))
    return float(sum(float(x) for x in args))


SAFE_FUNCTIONS: dict[str, Callable[..., Any]] = {
    "round": _safe_round,
    "roundup": _safe_roundup,
    "rounddown": _safe_rounddown,
    "ceil": lambda x: float(math.ceil(float(x))),
    "floor": lambda x: float(math.floor(float(x))),
    "min": lambda *args: float(min(float(a) for a in args)),
    "max": lambda *args: float(max(float(a) for a in args)),
    "clamp": _safe_clamp,
    "abs": lambda x: float(abs(float(x))),
    "sqrt": _safe_sqrt,
    "sum": _safe_sum,
    "if_else": _safe_if_else,
}

_SPECIAL_CALLS: frozenset[str] = frozenset({"ref", "param", "iferror"})

SAFE_CONSTANTS: dict[str, float] = {
    "pi": math.pi,
}

_BIN_OPS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_UNARY_OPS: dict[type[ast.unaryop], Callable[[Any], Any]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
    ast.Not: operator.not_,
}

_CMP_OPS: dict[type[ast.cmpop], Callable[[Any, Any], bool]] = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}


@dataclass(frozen=True)
class ParsedRef:
    item_code: str
    field: str  # "qty" (default) | "rate" | "cost"


def parse_ref_target(raw_target: str) -> ParsedRef:
    cleaned = (raw_target or "").strip()
    if not cleaned:
        raise FormulaSyntaxError("ref(...) target cannot be empty.")
    if "." in cleaned:
        item_code, field_raw = cleaned.split(".", 1)
        field_norm = field_raw.strip().lower()
        if field_norm in {"qty", "quantity", "computed_quantity"}:
            field_norm = "qty"
        elif field_norm in {"rate", "unit_rate", "unit_rate_usd"}:
            field_norm = "rate"
        elif field_norm in {"cost", "total_cost", "total_cost_usd"}:
            field_norm = "cost"
        else:
            raise FormulaSyntaxError(
                f"Unsupported ref field '{field_raw}'. Use .qty, .rate, or .cost."
            )
    else:
        item_code = cleaned
        field_norm = "qty"

    code = item_code.strip()
    if not code:
        raise FormulaSyntaxError("ref(...) item code cannot be empty.")
    return ParsedRef(item_code=code, field=field_norm)


def parse_param_target(raw_target: str) -> str:
    cleaned = (raw_target or "").strip()
    if not cleaned or not _IDENTIFIER_RE.match(cleaned):
        raise FormulaSyntaxError(f"Invalid param(...) key '{raw_target}'.")
    if cleaned not in ALLOWED_OUTLINE_PARAMS:
        raise FormulaSyntaxError(
            f"Unknown outline parameter '{cleaned}'. Allowed: {sorted(ALLOWED_OUTLINE_PARAMS)}"
        )
    return cleaned


def _parse_and_validate_ast(expression: str) -> ast.Expression:
    expr_str = (expression or "").strip()
    if not expr_str:
        raise FormulaSyntaxError("Formula expression cannot be empty.")
    if len(expr_str) > MAX_EXPRESSION_LENGTH:
        raise FormulaSyntaxError(
            f"Formula expression exceeds max length of {MAX_EXPRESSION_LENGTH} characters."
        )
    try:
        tree = ast.parse(expr_str, mode="eval")
    except SyntaxError as exc:
        raise FormulaSyntaxError(f"Invalid formula syntax: {exc.msg}") from exc

    node_count = 0
    for node in ast.walk(tree):
        node_count += 1
        if node_count > MAX_AST_NODES:
            raise FormulaSyntaxError(
                f"Formula expression is too complex (>{MAX_AST_NODES} AST nodes)."
            )
        if isinstance(
            node,
            (
                ast.Expression,
                ast.BinOp,
                ast.UnaryOp,
                ast.Compare,
                ast.BoolOp,
                ast.IfExp,
                ast.Load,
                ast.And,
                ast.Or,
            ),
        ):
            continue
        if isinstance(node, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow)):
            continue
        if isinstance(node, (ast.UAdd, ast.USub, ast.Not)):
            continue
        if isinstance(node, (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE)):
            continue
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float, str)):
                raise FormulaSyntaxError(
                    f"Unsupported constant type in formula: {type(node.value).__name__}"
                )
            continue
        if isinstance(node, ast.Name):
            if not _IDENTIFIER_RE.match(node.id) or node.id.startswith("__"):
                raise FormulaSyntaxError(f"Disallowed identifier: {node.id}")
            continue
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name):
                raise FormulaSyntaxError("Only direct function calls are allowed.")
            if node.keywords:
                raise FormulaSyntaxError("Keyword arguments are not supported in formulas.")
            fname = node.func.id
            if fname not in _SPECIAL_CALLS and fname not in SAFE_FUNCTIONS:
                raise FormulaSyntaxError(f"Function '{fname}' is not allowed in formulas.")
            if fname == "ref":
                if len(node.args) != 1 or not (
                    isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)
                ):
                    raise FormulaSyntaxError(
                        'ref(...) requires a single string literal, e.g. ref("STR-01").'
                    )
                parse_ref_target(node.args[0].value)
            elif fname == "param":
                if len(node.args) != 1 or not (
                    isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)
                ):
                    raise FormulaSyntaxError(
                        'param(...) requires a single string literal, e.g. param("gfa_sqm").'
                    )
                parse_param_target(node.args[0].value)
            elif fname == "iferror":
                if len(node.args) != 2:
                    raise FormulaSyntaxError(
                        "iferror(...) requires exactly two arguments: iferror(expr, fallback)."
                    )
            continue
        raise FormulaSyntaxError(f"Disallowed syntax element: {type(node).__name__}")

    return tree


def inspect_formula_details(expression: str) -> tuple[list[str], list[ParsedRef], list[str]]:
    """Return sorted unique input variable names, cross-item ref() dependencies, and outline param() keys."""
    tree = _parse_and_validate_ast(expression)
    variables: set[str] = set()
    refs: dict[tuple[str, str], ParsedRef] = {}
    params: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id == "ref" and len(node.args) == 1 and isinstance(node.args[0], ast.Constant):
                parsed = parse_ref_target(str(node.args[0].value))
                refs[(parsed.item_code, parsed.field)] = parsed
            elif node.func.id == "param" and len(node.args) == 1 and isinstance(node.args[0], ast.Constant):
                params.add(parse_param_target(str(node.args[0].value)))
            continue
        if isinstance(node, ast.Name):
            if node.id in SAFE_FUNCTIONS or node.id in SAFE_CONSTANTS or node.id in _SPECIAL_CALLS:
                continue
            variables.add(node.id)

    return sorted(variables), list(refs.values()), sorted(params)


def inspect_formula(expression: str) -> tuple[list[str], list[ParsedRef]]:
    """Return sorted unique input variable names and cross-item ref() dependencies."""
    variables, refs, _ = inspect_formula_details(expression)
    return variables, refs


def extract_variables(expression: str) -> list[str]:
    variables, _, _ = inspect_formula_details(expression)
    return variables


def extract_references(expression: str) -> list[ParsedRef]:
    _, refs, _ = inspect_formula_details(expression)
    return refs


def extract_parameters(expression: str) -> list[str]:
    _, _, params = inspect_formula_details(expression)
    return params


def apply_rounding(value: float, rounding_mode: str = "round_2") -> float:
    mode = (rounding_mode or "round_2").strip().lower()
    if mode not in ROUNDING_MODES:
        raise FormulaEvaluationError(f"Unsupported rounding_mode '{rounding_mode}'.")
    if not math.isfinite(value):
        raise FormulaEvaluationError("Formula produced a non-finite number.")
    if mode == "none":
        return float(value)
    if mode == "round_0":
        return float(round(value))
    if mode == "round_2":
        return float(round(value, 2))
    if mode == "round_3":
        return float(round(value, 3))
    if mode == "ceil":
        return float(math.ceil(value))
    if mode == "floor":
        return float(math.floor(value))
    if mode == "roundup_0":
        return _safe_roundup(value, 0)
    if mode == "roundup_neg1":
        return _safe_roundup(value, -1)
    if mode == "roundup_neg2":
        return _safe_roundup(value, -2)
    if mode == "roundup_neg5":
        return _safe_roundup(value, -5)
    return float(value)


def _eval_ast_node(
    node: ast.AST,
    variables: dict[str, float],
    ref_resolver: Callable[[ParsedRef], float] | None,
    params: dict[str, float] | None = None,
) -> Any:
    if isinstance(node, ast.Expression):
        return _eval_ast_node(node.body, variables, ref_resolver, params)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, str):
            return node.value
        return float(node.value)

    if isinstance(node, ast.Name):
        if node.id in SAFE_CONSTANTS:
            return SAFE_CONSTANTS[node.id]
        if node.id not in variables:
            raise FormulaEvaluationError(f"Missing input variable '{node.id}'.")
        val = float(variables[node.id])
        if not math.isfinite(val):
            raise FormulaEvaluationError(f"Variable '{node.id}' must be a finite number.")
        return val

    if isinstance(node, ast.UnaryOp):
        op_fn = _UNARY_OPS.get(type(node.op))
        if op_fn is None:
            raise FormulaSyntaxError(f"Unsupported unary operator: {type(node.op).__name__}")
        operand = _eval_ast_node(node.operand, variables, ref_resolver, params)
        return op_fn(operand)

    if isinstance(node, ast.BinOp):
        op_fn = _BIN_OPS.get(type(node.op))
        if op_fn is None:
            raise FormulaSyntaxError(f"Unsupported binary operator: {type(node.op).__name__}")
        left = float(_eval_ast_node(node.left, variables, ref_resolver, params))
        right = float(_eval_ast_node(node.right, variables, ref_resolver, params))
        if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and right == 0.0:
            raise FormulaEvaluationError("Division by zero in formula.")
        if isinstance(node.op, ast.Pow):
            if abs(right) > MAX_EXPONENT_ABS or abs(left) > MAX_BASE_FOR_POWER:
                raise FormulaEvaluationError("Exponentiation bounds exceeded in formula.")
        try:
            res = float(op_fn(left, right))
        except OverflowError as exc:
            raise FormulaEvaluationError("Numeric overflow in formula.") from exc
        if not math.isfinite(res):
            raise FormulaEvaluationError("Formula evaluation resulted in NaN or Infinity.")
        return res

    if isinstance(node, ast.Compare):
        left = _eval_ast_node(node.left, variables, ref_resolver, params)
        for op, comparator in zip(node.ops, node.comparators):
            cmp_fn = _CMP_OPS.get(type(op))
            if cmp_fn is None:
                raise FormulaSyntaxError(f"Unsupported comparison operator: {type(op).__name__}")
            right = _eval_ast_node(comparator, variables, ref_resolver, params)
            if not cmp_fn(left, right):
                return False
            left = right
        return True

    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            for val_node in node.values:
                if not bool(_eval_ast_node(val_node, variables, ref_resolver, params)):
                    return False
            return True
        if isinstance(node.op, ast.Or):
            for val_node in node.values:
                if bool(_eval_ast_node(val_node, variables, ref_resolver, params)):
                    return True
            return False
        raise FormulaSyntaxError(f"Unsupported boolean operator: {type(node.op).__name__}")

    if isinstance(node, ast.IfExp):
        cond = bool(_eval_ast_node(node.test, variables, ref_resolver, params))
        branch = node.body if cond else node.orelse
        return float(_eval_ast_node(branch, variables, ref_resolver, params))

    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        fname = node.func.id
        if fname == "iferror":
            try:
                primary = float(_eval_ast_node(node.args[0], variables, ref_resolver, params))
                if not math.isfinite(primary):
                    raise FormulaEvaluationError("Non-finite primary value.")
                return primary
            except FormulaEvaluationError:
                fallback = float(_eval_ast_node(node.args[1], variables, ref_resolver, params))
                if not math.isfinite(fallback):
                    raise FormulaEvaluationError("iferror() fallback produced non-finite value.")
                return fallback
        if fname == "ref":
            parsed = parse_ref_target(str(node.args[0].value))  # type: ignore[attr-defined]
            if ref_resolver is None:
                raise FormulaEvaluationError(
                    f'Reference ref("{parsed.item_code}.{parsed.field}") is not available in standalone evaluation.'
                )
            val = float(ref_resolver(parsed))
            if not math.isfinite(val):
                raise FormulaEvaluationError(
                    f'Referenced item "{parsed.item_code}.{parsed.field}" is not finite.'
                )
            return val
        if fname == "param":
            key = parse_param_target(str(node.args[0].value))  # type: ignore[attr-defined]
            if params is None or key not in params:
                raise FormulaEvaluationError(f"Missing outline parameter '{key}'.")
            val = float(params[key])
            if not math.isfinite(val):
                raise FormulaEvaluationError(f"Outline parameter '{key}' must be a finite number.")
            return val
        fn = SAFE_FUNCTIONS.get(fname)
        if fn is None:
            raise FormulaSyntaxError(f"Function '{fname}' is not allowed.")
        eval_args = [_eval_ast_node(arg, variables, ref_resolver, params) for arg in node.args]
        try:
            res = float(fn(*eval_args))
        except (TypeError, ValueError, ZeroDivisionError) as exc:
            raise FormulaEvaluationError(f"Error calling {fname}(): {exc}") from exc
        if not math.isfinite(res):
            raise FormulaEvaluationError(f"Function {fname}() produced non-finite value.")
        return res

    raise FormulaSyntaxError(f"Unsupported AST node: {type(node).__name__}")


def build_substituted_trace(
    expression: str,
    variables: dict[str, float],
    ref_resolver: Callable[[ParsedRef], float] | None = None,
    params: dict[str, float] | None = None,
) -> str:
    """Produce a readable expression string with variables, params & refs substituted by numeric values."""
    tree = _parse_and_validate_ast(expression)

    def _fmt(val: float) -> str:
        if val == int(val):
            return str(int(val))
        return f"{val:.4f}".rstrip("0").rstrip(".")

    def _render(node: ast.AST) -> str:
        if isinstance(node, ast.Expression):
            return _render(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str):
                return repr(node.value)
            return _fmt(float(node.value))
        if isinstance(node, ast.Name):
            if node.id in SAFE_CONSTANTS:
                return _fmt(SAFE_CONSTANTS[node.id])
            if node.id in variables:
                return _fmt(float(variables[node.id]))
            return node.id
        if isinstance(node, ast.UnaryOp):
            sym = "+" if isinstance(node.op, ast.UAdd) else "-" if isinstance(node.op, ast.USub) else "not "
            return f"({sym}{_render(node.operand)})"
        if isinstance(node, ast.BinOp):
            op_map = {
                ast.Add: "+",
                ast.Sub: "-",
                ast.Mult: "*",
                ast.Div: "/",
                ast.FloorDiv: "//",
                ast.Mod: "%",
                ast.Pow: "**",
            }
            op_sym = op_map.get(type(node.op), "?")
            return f"({_render(node.left)} {op_sym} {_render(node.right)})"
        if isinstance(node, ast.Compare):
            cmp_map = {
                ast.Eq: "==",
                ast.NotEq: "!=",
                ast.Lt: "<",
                ast.LtE: "<=",
                ast.Gt: ">",
                ast.GtE: ">=",
            }
            parts = [_render(node.left)]
            for op, comp in zip(node.ops, node.comparators):
                parts.append(cmp_map.get(type(op), "?"))
                parts.append(_render(comp))
            return "(" + " ".join(parts) + ")"
        if isinstance(node, ast.BoolOp):
            joiner = " and " if isinstance(node.op, ast.And) else " or "
            return "(" + joiner.join(_render(v) for v in node.values) + ")"
        if isinstance(node, ast.IfExp):
            return f"({_render(node.body)} if {_render(node.test)} else {_render(node.orelse)})"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id == "ref" and ref_resolver is not None:
                parsed = parse_ref_target(str(node.args[0].value))  # type: ignore[attr-defined]
                try:
                    return _fmt(float(ref_resolver(parsed)))
                except FormulaEvaluationError:
                    return f'ref("{parsed.item_code}.{parsed.field}")'
            if node.func.id == "param":
                key = parse_param_target(str(node.args[0].value))  # type: ignore[attr-defined]
                if params is not None and key in params:
                    return _fmt(float(params[key]))
                return f'param("{key}")'
            args_str = ", ".join(_render(a) for a in node.args)
            return f"{node.func.id}({args_str})"
        return "?"

    rendered = _render(tree)
    if rendered.startswith("(") and rendered.endswith(")"):
        return rendered[1:-1]
    return rendered


def evaluate_expression(
    expression: str,
    variables: dict[str, Any] | None = None,
    *,
    rounding_mode: str = "round_2",
    ref_resolver: Callable[[ParsedRef], float] | None = None,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Safely evaluate a formula expression and return raw value, rounded value, and trace."""
    tree = _parse_and_validate_ast(expression)
    clean_vars: dict[str, float] = {}
    for k, v in (variables or {}).items():
        if v is None or isinstance(v, bool):
            continue
        try:
            clean_vars[str(k)] = float(v)
        except (TypeError, ValueError) as exc:
            raise FormulaEvaluationError(f"Variable '{k}' must be numeric, got {v!r}.") from exc

    clean_params: dict[str, float] | None = None
    if params is not None:
        clean_params = {}
        for k, v in params.items():
            if v is None or isinstance(v, bool):
                continue
            try:
                clean_params[str(k)] = float(v)
            except (TypeError, ValueError) as exc:
                raise FormulaEvaluationError(f"Parameter '{k}' must be numeric, got {v!r}.") from exc

    raw_val = float(_eval_ast_node(tree, clean_vars, ref_resolver, clean_params))
    if not math.isfinite(raw_val):
        raise FormulaEvaluationError("Formula evaluation produced non-finite result.")
    rounded_val = apply_rounding(raw_val, rounding_mode=rounding_mode)
    trace_expr = build_substituted_trace(
        expression, clean_vars, ref_resolver=ref_resolver, params=clean_params
    )
    return {
        "raw_value": raw_val,
        "value": rounded_val,
        "rounding_mode": rounding_mode,
        "substituted_expression": trace_expr,
    }


def validate_formula_definition(
    expression: str,
    variables_schema: list[dict[str, Any]] | None = None,
    rounding_mode: str = "round_2",
) -> tuple[list[str], list[ParsedRef]]:
    """Validate syntax, AST whitelist, rounding mode, and declared variable schema completeness."""
    if rounding_mode not in ROUNDING_MODES:
        raise FormulaSyntaxError(
            f"Unsupported rounding_mode '{rounding_mode}'. Allowed: {sorted(ROUNDING_MODES)}"
        )
    used_vars, refs, params_used = inspect_formula_details(expression)
    declared_names: set[str] = set()
    for v in variables_schema or []:
        name = str(v.get("name") or "").strip()
        if not name or not _IDENTIFIER_RE.match(name):
            raise FormulaSyntaxError(f"Invalid variable name '{name}' in variables_schema.")
        if name in declared_names:
            raise FormulaSyntaxError(f"Duplicate variable '{name}' in variables_schema.")
        if name in SAFE_FUNCTIONS or name in SAFE_CONSTANTS or name in _SPECIAL_CALLS:
            raise FormulaSyntaxError(f"Variable name '{name}' conflicts with reserved keyword/function.")
        declared_names.add(name)

    if variables_schema is not None:
        undeclared = [v for v in used_vars if v not in declared_names]
        if undeclared:
            raise FormulaSyntaxError(
                f"Formula references undeclared variable(s): {', '.join(undeclared)}."
            )

    # Dry-run with safe non-zero defaults if no cross-item refs block it
    if not refs:
        dummy_vars: dict[str, float] = {}
        for v in variables_schema or []:
            name = str(v["name"])
            default_val = v.get("default")
            if default_val is not None:
                dummy_vars[name] = float(default_val)
            else:
                min_v = v.get("min")
                dummy_vars[name] = float(min_v) if (min_v is not None and float(min_v) > 0) else 1.0
        for name in used_vars:
            dummy_vars.setdefault(name, 1.0)
        dummy_params = {p: 1.0 for p in params_used}
        evaluate_expression(expression, dummy_vars, rounding_mode=rounding_mode, params=dummy_params)

    return used_vars, refs


def resolve_evaluation_order(
    dependencies_by_code: dict[str, list[str]],
) -> list[str]:
    """Topologically sort item codes so referenced items evaluate before dependents.

    Raises FormulaEvaluationError on missing targets or circular dependencies.
    """
    all_codes = list(dependencies_by_code.keys())
    known = set(all_codes)

    in_degree: dict[str, int] = {code: 0 for code in all_codes}
    dependents: dict[str, list[str]] = defaultdict(list)

    for code, deps in dependencies_by_code.items():
        seen_deps: set[str] = set()
        for dep in deps:
            if dep == code:
                raise FormulaEvaluationError(f"Self-reference detected on BOQ item '{code}'.")
            if dep not in known:
                raise FormulaEvaluationError(
                    f"BOQ item '{code}' references unknown item_code '{dep}'."
                )
            if dep in seen_deps:
                continue
            seen_deps.add(dep)
            dependents[dep].append(code)
            in_degree[code] += 1

    queue = deque([code for code in all_codes if in_degree[code] == 0])
    ordered: list[str] = []

    while queue:
        curr = queue.popleft()
        ordered.append(curr)
        for nxt in dependents[curr]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                queue.append(nxt)

    if len(ordered) != len(all_codes):
        cycled = [code for code, deg in in_degree.items() if deg > 0]
        raise FormulaEvaluationError(
            f"Circular dependency detected among BOQ items: {' -> '.join(cycled)}."
        )

    return ordered


def translate_expression_to_excel(
    expression: str,
    var_to_cell: dict[str, str],
    ref_to_cell: dict[tuple[str, str], str] | None = None,
    param_to_cell: dict[str, str] | None = None,
) -> str | None:
    """Best-effort AST-to-Excel formula translator for openpyxl export (returns '=...' or None)."""
    try:
        tree = _parse_and_validate_ast(expression)
    except FormulaSyntaxError:
        return None

    refs_map = ref_to_cell or {}
    params_map = param_to_cell or {}

    def _to_excel(node: ast.AST) -> str | None:
        if isinstance(node, ast.Expression):
            return _to_excel(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str):
                return f'"{node.value}"'
            val = float(node.value)
            return str(int(val)) if val == int(val) else str(val)
        if isinstance(node, ast.Name):
            if node.id == "pi":
                return "PI()"
            return var_to_cell.get(node.id)
        if isinstance(node, ast.UnaryOp):
            inner = _to_excel(node.operand)
            if inner is None:
                return None
            if isinstance(node.op, ast.UAdd):
                return inner
            if isinstance(node.op, ast.USub):
                if isinstance(node.operand, ast.Constant) and isinstance(node.operand.value, (int, float)):
                    return f"-{inner}"
                return f"-({inner})"
            if isinstance(node.op, ast.Not):
                return f"NOT({inner})"
            return None
        if isinstance(node, ast.BinOp):
            left = _to_excel(node.left)
            right = _to_excel(node.right)
            if left is None or right is None:
                return None
            if isinstance(node.op, ast.Add):
                return f"({left}+{right})"
            if isinstance(node.op, ast.Sub):
                return f"({left}-{right})"
            if isinstance(node.op, ast.Mult):
                return f"({left}*{right})"
            if isinstance(node.op, ast.Div):
                return f"({left}/{right})"
            if isinstance(node.op, ast.FloorDiv):
                return f"INT({left}/{right})"
            if isinstance(node.op, ast.Mod):
                return f"MOD({left},{right})"
            if isinstance(node.op, ast.Pow):
                return f"POWER({left},{right})"
            return None
        if isinstance(node, ast.Compare):
            if len(node.ops) != 1 or len(node.comparators) != 1:
                return None
            left = _to_excel(node.left)
            right = _to_excel(node.comparators[0])
            if left is None or right is None:
                return None
            cmp_map = {
                ast.Eq: "=",
                ast.NotEq: "<>",
                ast.Lt: "<",
                ast.LtE: "<=",
                ast.Gt: ">",
                ast.GtE: ">=",
            }
            sym = cmp_map.get(type(node.ops[0]))
            return f"{left}{sym}{right}" if sym else None
        if isinstance(node, ast.BoolOp):
            args = [_to_excel(v) for v in node.values]
            if any(a is None for a in args):
                return None
            fn = "AND" if isinstance(node.op, ast.And) else "OR"
            return f"{fn}({','.join(a for a in args if a is not None)})"
        if isinstance(node, ast.IfExp):
            cond = _to_excel(node.test)
            t_val = _to_excel(node.body)
            f_val = _to_excel(node.orelse)
            if cond is None or t_val is None or f_val is None:
                return None
            return f"IF({cond},{t_val},{f_val})"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            fname = node.func.id
            if fname == "ref":
                parsed = parse_ref_target(str(node.args[0].value))  # type: ignore[attr-defined]
                return refs_map.get((parsed.item_code, parsed.field))
            if fname == "param":
                key = parse_param_target(str(node.args[0].value))  # type: ignore[attr-defined]
                return params_map.get(key)
            args = [_to_excel(a) for a in node.args]
            if any(a is None for a in args):
                return None
            clean_args = [a for a in args if a is not None]
            if fname == "round":
                if len(clean_args) == 1:
                    return f"ROUND({clean_args[0]},0)"
                return f"ROUND({clean_args[0]},{clean_args[1]})"
            if fname == "roundup":
                if len(clean_args) == 1:
                    return f"ROUNDUP({clean_args[0]},0)"
                return f"ROUNDUP({clean_args[0]},{clean_args[1]})"
            if fname == "rounddown":
                if len(clean_args) == 1:
                    return f"ROUNDDOWN({clean_args[0]},0)"
                return f"ROUNDDOWN({clean_args[0]},{clean_args[1]})"
            if fname == "ceil" and len(clean_args) == 1:
                return f"ROUNDUP({clean_args[0]},0)"
            if fname == "floor" and len(clean_args) == 1:
                return f"ROUNDDOWN({clean_args[0]},0)"
            if fname == "clamp" and len(clean_args) == 3:
                return f"MIN(MAX({clean_args[0]},{clean_args[1]}),{clean_args[2]})"
            if fname == "iferror" and len(clean_args) == 2:
                return f"IFERROR({clean_args[0]},{clean_args[1]})"
            if fname == "if_else" and len(clean_args) == 3:
                return f"IF({clean_args[0]},{clean_args[1]},{clean_args[2]})"
            excel_fn_map = {
                "min": "MIN",
                "max": "MAX",
                "abs": "ABS",
                "sqrt": "SQRT",
                "sum": "SUM",
            }
            ex_fn = excel_fn_map.get(fname)
            if ex_fn:
                return f"{ex_fn}({','.join(clean_args)})"
        return None

    body = _to_excel(tree)
    if not body:
        return None
    if body.startswith("(") and body.endswith(")"):
        body = body[1:-1]
    return f"={body}"
