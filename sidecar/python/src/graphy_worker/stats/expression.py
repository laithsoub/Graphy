"""Restricted mathematical expression parser and safe evaluator for custom nonlinear equations.

Never uses eval(), exec(), compile(), or attribute lookups on project text.
Enforces bounded length (512 chars), AST node count (128), nesting depth (16), and a strict
allowlist of pure mathematical functions.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

import numpy as np

from ..errors import InvalidInputError

MAX_EXPR_LEN = 512
MAX_AST_NODES = 128
MAX_DEPTH = 16

_SAFE_FUNCS: dict[str, tuple[int, Callable[..., np.ndarray]]] = {
    "exp": (1, np.exp),
    "log": (1, np.log),
    "ln": (1, np.log),
    "log10": (1, np.log10),
    "log2": (1, np.log2),
    "sqrt": (1, np.sqrt),
    "abs": (1, np.abs),
    "sin": (1, np.sin),
    "cos": (1, np.cos),
    "tan": (1, np.tan),
    "sinh": (1, np.sinh),
    "cosh": (1, np.cosh),
    "tanh": (1, np.tanh),
    "pow": (2, np.power),
    "min": (2, np.minimum),
    "max": (2, np.maximum),
}

_BUILTIN_CONSTS: dict[str, float] = {
    "pi": math.pi,
    "e": math.e,
}


@dataclass(frozen=True)
class _Token:
    kind: str  # NUM, IDENT, OP, LPAREN, RPAREN, COMMA, EOF
    text: str


def _tokenize(expr: str) -> list[_Token]:
    if not isinstance(expr, str) or not expr.strip():
        raise InvalidInputError("Custom equation cannot be empty.")
    if len(expr) > MAX_EXPR_LEN:
        raise InvalidInputError(f"Custom equation exceeds maximum length of {MAX_EXPR_LEN} characters.")
    tokens: list[_Token] = []
    i = 0
    n = len(expr)
    while i < n:
        ch = expr[i]
        if ch.isspace():
            i += 1
            continue
        if ch.isdigit() or (ch == "." and i + 1 < n and expr[i + 1].isdigit()):
            start = i
            has_dot = ch == "."
            i += 1
            while i < n and (expr[i].isdigit() or (expr[i] == "." and not has_dot)):
                if expr[i] == ".":
                    has_dot = True
                i += 1
            if i < n and expr[i] in ("e", "E"):
                i += 1
                if i < n and expr[i] in ("+", "-"):
                    i += 1
                exp_start = i
                while i < n and expr[i].isdigit():
                    i += 1
                if i == exp_start:
                    raise InvalidInputError(f"Invalid scientific notation near position {start}.")
            tokens.append(_Token("NUM", expr[start:i]))
            continue
        if ch.isalpha() or ch == "_":
            start = i
            i += 1
            while i < n and (expr[i].isalnum() or expr[i] == "_"):
                i += 1
            tokens.append(_Token("IDENT", expr[start:i]))
            continue
        if ch == "*" and i + 1 < n and expr[i + 1] == "*":
            tokens.append(_Token("OP", "^"))
            i += 2
            continue
        if ch in "+-*/^":
            tokens.append(_Token("OP", ch))
            i += 1
            continue
        if ch == "(":
            tokens.append(_Token("LPAREN", ch))
            i += 1
            continue
        if ch == ")":
            tokens.append(_Token("RPAREN", ch))
            i += 1
            continue
        if ch == ",":
            tokens.append(_Token("COMMA", ch))
            i += 1
            continue
        raise InvalidInputError(f"Forbidden character '{ch}' in custom equation.")
    tokens.append(_Token("EOF", ""))
    return tokens


class _Node:
    pass


@dataclass(frozen=True)
class _Num(_Node):
    value: float


@dataclass(frozen=True)
class _Var(_Node):
    name: str


@dataclass(frozen=True)
class _Unary(_Node):
    op: str
    operand: _Node


@dataclass(frozen=True)
class _Binary(_Node):
    op: str
    left: _Node
    right: _Node


@dataclass(frozen=True)
class _Call(_Node):
    func: str
    args: tuple[_Node, ...]


class SafeEquation:
    """Compiled restricted AST that evaluates vectorized NumPy expressions safely."""

    def __init__(
        self,
        source: str,
        root: _Node,
        allowed_params: tuple[str, ...],
        constants: dict[str, float],
    ) -> None:
        self.source = source
        self._root = root
        self.allowed_params = allowed_params
        self.constants = dict(constants)

    def evaluate(self, x: np.ndarray, params: dict[str, float]) -> np.ndarray:
        with np.errstate(all="ignore"):
            out = self._eval_node(self._root, x, params)
            arr = np.broadcast_to(np.asarray(out, dtype=np.float64), x.shape).copy()
        return arr

    def _eval_node(self, node: _Node, x: np.ndarray, params: dict[str, float]) -> np.ndarray:
        if isinstance(node, _Num):
            return np.full_like(x, node.value, dtype=np.float64)
        if isinstance(node, _Var):
            if node.name in ("X", "x"):
                return x
            if node.name in params:
                return np.full_like(x, float(params[node.name]), dtype=np.float64)
            if node.name in self.constants:
                return np.full_like(x, float(self.constants[node.name]), dtype=np.float64)
            return np.full_like(x, _BUILTIN_CONSTS[node.name], dtype=np.float64)
        if isinstance(node, _Unary):
            v = self._eval_node(node.operand, x, params)
            return -v if node.op == "-" else v
        if isinstance(node, _Binary):
            l = self._eval_node(node.left, x, params)
            r = self._eval_node(node.right, x, params)
            if node.op == "+":
                return l + r
            if node.op == "-":
                return l - r
            if node.op == "*":
                return l * r
            if node.op == "/":
                return l / r
            if node.op == "^":
                return np.power(l, r)
        if isinstance(node, _Call):
            _, fn = _SAFE_FUNCS[node.func]
            eval_args = [self._eval_node(a, x, params) for a in node.args]
            return fn(*eval_args)
        raise InvalidInputError("Invalid expression AST node.")


class _Parser:
    def __init__(self, tokens: list[_Token], allowed_vars: set[str]) -> None:
        self._tokens = tokens
        self._pos = 0
        self._allowed = allowed_vars
        self._nodes = 0

    def _peek(self) -> _Token:
        return self._tokens[self._pos]

    def _consume(self, expected: str | None = None) -> _Token:
        tok = self._tokens[self._pos]
        if expected is not None and tok.kind != expected:
            raise InvalidInputError(f"Expected {expected}, found '{tok.text}' in custom equation.")
        self._pos += 1
        return tok

    def _count(self, depth: int) -> None:
        self._nodes += 1
        if self._nodes > MAX_AST_NODES:
            raise InvalidInputError(f"Custom equation exceeds complexity limit ({MAX_AST_NODES} nodes).")
        if depth > MAX_DEPTH:
            raise InvalidInputError(f"Custom equation exceeds maximum nesting depth ({MAX_DEPTH}).")

    def parse(self) -> _Node:
        node = self._parse_add(0)
        if self._peek().kind != "EOF":
            raise InvalidInputError(f"Unexpected token '{self._peek().text}' in custom equation.")
        return node

    def _parse_add(self, depth: int) -> _Node:
        left = self._parse_mul(depth)
        while self._peek().kind == "OP" and self._peek().text in ("+", "-"):
            op = self._consume().text
            right = self._parse_mul(depth)
            self._count(depth)
            left = _Binary(op, left, right)
        return left

    def _parse_mul(self, depth: int) -> _Node:
        left = self._parse_unary(depth)
        while self._peek().kind == "OP" and self._peek().text in ("*", "/"):
            op = self._consume().text
            right = self._parse_unary(depth)
            self._count(depth)
            left = _Binary(op, left, right)
        return left

    def _parse_unary(self, depth: int) -> _Node:
        if self._peek().kind == "OP" and self._peek().text in ("+", "-"):
            op = self._consume().text
            operand = self._parse_unary(depth + 1)
            self._count(depth + 1)
            return _Unary(op, operand)
        return self._parse_power(depth)

    def _parse_power(self, depth: int) -> _Node:
        base = self._parse_primary(depth)
        if self._peek().kind == "OP" and self._peek().text == "^":
            self._consume()
            exp = self._parse_unary(depth + 1)  # right-associative, allows x^-2
            self._count(depth + 1)
            return _Binary("^", base, exp)
        return base

    def _parse_primary(self, depth: int) -> _Node:
        tok = self._peek()
        if tok.kind == "NUM":
            self._consume()
            val = float(tok.text)
            if not math.isfinite(val):
                raise InvalidInputError(f"Non-finite constant '{tok.text}' in custom equation.")
            self._count(depth)
            return _Num(val)
        if tok.kind == "IDENT":
            name = self._consume().text
            if self._peek().kind == "LPAREN":
                if name not in _SAFE_FUNCS:
                    raise InvalidInputError(
                        f"Function '{name}' is not in the allowed math function allowlist."
                    )
                arity, _ = _SAFE_FUNCS[name]
                self._consume("LPAREN")
                args: list[_Node] = []
                if self._peek().kind != "RPAREN":
                    args.append(self._parse_add(depth + 1))
                    while self._peek().kind == "COMMA":
                        self._consume("COMMA")
                        args.append(self._parse_add(depth + 1))
                self._consume("RPAREN")
                if len(args) != arity:
                    raise InvalidInputError(
                        f"Function '{name}' expects {arity} argument(s), got {len(args)}."
                    )
                self._count(depth + 1)
                return _Call(name, tuple(args))
            if name not in self._allowed:
                raise InvalidInputError(
                    f"Undeclared identifier '{name}' in custom equation. Declare all parameters explicitly."
                )
            self._count(depth)
            return _Var(name)
        if tok.kind == "LPAREN":
            self._consume("LPAREN")
            inner = self._parse_add(depth + 1)
            self._consume("RPAREN")
            return inner
        raise InvalidInputError(f"Unexpected token '{tok.text}' in custom equation.")


def compile_custom_equation(
    equation: str,
    parameter_names: list[str],
    constants: dict[str, float] | None = None,
) -> SafeEquation:
    """Compile and validate a restricted custom equation string against declared parameters & constants."""
    consts: dict[str, float] = {}
    if constants:
        for k, v in constants.items():
            if not isinstance(k, str) or not k.isidentifier():
                raise InvalidInputError(f"Invalid constant name '{k}'.")
            fv = float(v)
            if not math.isfinite(fv):
                raise InvalidInputError(f"Constant '{k}' must be finite.")
            consts[k] = fv

    clean_params: list[str] = []
    for p in parameter_names:
        if not isinstance(p, str) or not p.isidentifier():
            raise InvalidInputError(f"Invalid parameter name '{p}'.")
        if p in ("X", "x") or p in _SAFE_FUNCS or p in _BUILTIN_CONSTS or p in consts:
            raise InvalidInputError(f"Parameter name '{p}' conflicts with a reserved symbol or constant.")
        if p in clean_params:
            raise InvalidInputError(f"Duplicate parameter name '{p}'.")
        clean_params.append(p)
    if not clean_params:
        raise InvalidInputError("Custom equation must declare at least one parameter.")

    allowed = set(clean_params) | set(consts.keys()) | set(_BUILTIN_CONSTS.keys()) | {"X", "x"}
    tokens = _tokenize(equation)
    root = _Parser(tokens, allowed).parse()
    return SafeEquation(equation, root, tuple(clean_params), consts)
