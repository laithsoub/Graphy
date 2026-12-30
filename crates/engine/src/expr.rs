//! Pure-Rust safe recursive-descent mathematical expression evaluator for Phase 4 computed columns
//! and custom data transforms. Strictly bounded, zero eval, and finite-only results.
use document::Fallible;
use std::collections::BTreeMap;

#[derive(Clone, Debug)]
enum Token {
    Num(f64),
    Ident(String),
    Plus,
    Minus,
    Star,
    Slash,
    Caret,
    LParen,
    RParen,
    Comma,
}

fn tokenize(input: &str) -> Fallible<Vec<Token>> {
    if input.len() > 2048 {
        return Err("Expression exceeds 2048 characters.".into());
    }
    let chars: Vec<char> = input.chars().collect();
    let mut i = 0;
    let mut out = Vec::new();
    while i < chars.len() {
        let ch = chars[i];
        if ch.is_whitespace() {
            i += 1;
            continue;
        }
        if ch == '[' {
            // Bracketed column reference like [Low dose]
            i += 1;
            let start = i;
            while i < chars.len() && chars[i] != ']' {
                i += 1;
            }
            if i >= chars.len() {
                return Err("Unterminated '[' column reference.".into());
            }
            let name: String = chars[start..i].iter().collect();
            let trimmed = name.trim();
            if trimmed.is_empty() {
                return Err("Empty column reference '[]'.".into());
            }
            out.push(Token::Ident(trimmed.to_owned()));
            i += 1;
            continue;
        }
        if ch.is_ascii_digit() || (ch == '.' && i + 1 < chars.len() && chars[i + 1].is_ascii_digit())
        {
            let start = i;
            while i < chars.len() && (chars[i].is_ascii_digit() || chars[i] == '.') {
                i += 1;
            }
            if i < chars.len() && (chars[i] == 'e' || chars[i] == 'E') {
                i += 1;
                if i < chars.len() && (chars[i] == '+' || chars[i] == '-') {
                    i += 1;
                }
                while i < chars.len() && chars[i].is_ascii_digit() {
                    i += 1;
                }
            }
            let s: String = chars[start..i].iter().collect();
            let n = s
                .parse::<f64>()
                .ok()
                .filter(|v| v.is_finite())
                .ok_or_else(|| format!("Invalid numeric literal '{s}'."))?;
            out.push(Token::Num(n));
            continue;
        }
        if ch.is_ascii_alphabetic() || ch == '_' {
            let start = i;
            while i < chars.len() && (chars[i].is_ascii_alphanumeric() || chars[i] == '_') {
                i += 1;
            }
            let s: String = chars[start..i].iter().collect();
            out.push(Token::Ident(s));
            continue;
        }
        match ch {
            '+' => out.push(Token::Plus),
            '-' => out.push(Token::Minus),
            '*' => {
                if i + 1 < chars.len() && chars[i + 1] == '*' {
                    out.push(Token::Caret);
                    i += 1;
                } else {
                    out.push(Token::Star);
                }
            }
            '/' => out.push(Token::Slash),
            '^' => out.push(Token::Caret),
            '(' => out.push(Token::LParen),
            ')' => out.push(Token::RParen),
            ',' => out.push(Token::Comma),
            _ => return Err(format!("Unexpected character '{ch}' in expression.")),
        }
        i += 1;
    }
    if out.is_empty() {
        return Err("Expression cannot be empty.".into());
    }
    Ok(out)
}

#[derive(Clone, Debug)]
pub enum Expr {
    Num(f64),
    Var(String),
    Neg(Box<Expr>),
    BinOp {
        op: BinOp,
        lhs: Box<Expr>,
        rhs: Box<Expr>,
    },
    Call {
        name: String,
        args: Vec<Expr>,
    },
}

#[derive(Clone, Copy, Debug)]
pub enum BinOp {
    Add,
    Sub,
    Mul,
    Div,
    Pow,
}

struct Parser {
    tokens: Vec<Token>,
    pos: usize,
}

impl Parser {
    fn peek(&self) -> Option<&Token> {
        self.tokens.get(self.pos)
    }

    fn next(&mut self) -> Option<Token> {
        if self.pos < self.tokens.len() {
            let tok = self.tokens[self.pos].clone();
            self.pos += 1;
            Some(tok)
        } else {
            None
        }
    }

    fn parse_add(&mut self, depth: usize) -> Fallible<Expr> {
        if depth > 48 {
            return Err("Expression nesting is too deep.".into());
        }
        let mut lhs = self.parse_mul(depth + 1)?;
        while let Some(tok) = self.peek() {
            let op = match tok {
                Token::Plus => BinOp::Add,
                Token::Minus => BinOp::Sub,
                _ => break,
            };
            self.next();
            let rhs = self.parse_mul(depth + 1)?;
            lhs = Expr::BinOp {
                op,
                lhs: Box::new(lhs),
                rhs: Box::new(rhs),
            };
        }
        Ok(lhs)
    }

    fn parse_mul(&mut self, depth: usize) -> Fallible<Expr> {
        let mut lhs = self.parse_pow(depth + 1)?;
        while let Some(tok) = self.peek() {
            let op = match tok {
                Token::Star => BinOp::Mul,
                Token::Slash => BinOp::Div,
                _ => break,
            };
            self.next();
            let rhs = self.parse_pow(depth + 1)?;
            lhs = Expr::BinOp {
                op,
                lhs: Box::new(lhs),
                rhs: Box::new(rhs),
            };
        }
        Ok(lhs)
    }

    fn parse_pow(&mut self, depth: usize) -> Fallible<Expr> {
        let base = self.parse_unary(depth + 1)?;
        if matches!(self.peek(), Some(Token::Caret)) {
            self.next();
            let exp = self.parse_pow(depth + 1)?;
            Ok(Expr::BinOp {
                op: BinOp::Pow,
                lhs: Box::new(base),
                rhs: Box::new(exp),
            })
        } else {
            Ok(base)
        }
    }

    fn parse_unary(&mut self, depth: usize) -> Fallible<Expr> {
        if matches!(self.peek(), Some(Token::Minus)) {
            self.next();
            return Ok(Expr::Neg(Box::new(self.parse_unary(depth + 1)?)));
        }
        if matches!(self.peek(), Some(Token::Plus)) {
            self.next();
            return self.parse_unary(depth + 1);
        }
        self.parse_primary(depth + 1)
    }

    fn parse_primary(&mut self, depth: usize) -> Fallible<Expr> {
        match self.next() {
            Some(Token::Num(n)) => Ok(Expr::Num(n)),
            Some(Token::Ident(name)) => {
                if matches!(self.peek(), Some(Token::LParen)) {
                    self.next();
                    let mut args = Vec::new();
                    if !matches!(self.peek(), Some(Token::RParen)) {
                        loop {
                            args.push(self.parse_add(depth + 1)?);
                            if matches!(self.peek(), Some(Token::Comma)) {
                                self.next();
                            } else {
                                break;
                            }
                        }
                    }
                    if !matches!(self.next(), Some(Token::RParen)) {
                        return Err(format!("Expected ')' after arguments to '{name}'."));
                    }
                    Ok(Expr::Call {
                        name: name.to_ascii_lowercase(),
                        args,
                    })
                } else {
                    Ok(Expr::Var(name))
                }
            }
            Some(Token::LParen) => {
                let inner = self.parse_add(depth + 1)?;
                if !matches!(self.next(), Some(Token::RParen)) {
                    return Err("Expected closing ')'.".into());
                }
                Ok(inner)
            }
            _ => Err("Unexpected token in expression.".into()),
        }
    }
}

pub fn parse_expr(input: &str) -> Fallible<Expr> {
    let tokens = tokenize(input)?;
    let mut parser = Parser { tokens, pos: 0 };
    let expr = parser.parse_add(0)?;
    if parser.pos != parser.tokens.len() {
        return Err("Unexpected trailing tokens in expression.".into());
    }
    Ok(expr)
}

/// Acklam's inverse standard normal CDF approximation (probit), accurate to < 1.15e-9.
pub fn probit(p: f64) -> Option<f64> {
    if !p.is_finite() || p <= 0.0 || p >= 1.0 {
        return None;
    }
    const A: [f64; 6] = [
        -3.969683028665376e+01,
        2.209460984245205e+02,
        -2.759285104469687e+02,
        1.383577518672690e+02,
        -3.066479806614716e+01,
        2.506628277459239e+00,
    ];
    const B: [f64; 5] = [
        -5.447609879822406e+01,
        1.615858368580409e+02,
        -1.556989798598866e+02,
        6.680131188771972e+01,
        -1.328068155288572e+01,
    ];
    const C: [f64; 6] = [
        -7.784894002430293e-03,
        -3.223964580411365e-01,
        -2.400758277161838e+00,
        -2.549732539343734e+00,
        4.374664141464968e+00,
        2.938163982698783e+00,
    ];
    const D: [f64; 4] = [
        7.784695709041462e-03,
        3.224671290700398e-01,
        2.445134137142996e+00,
        3.754408661907416e+00,
    ];
    const P_LOW: f64 = 0.02425;
    const P_HIGH: f64 = 1.0 - P_LOW;

    let z = if p < P_LOW {
        let q = (-2.0 * p.ln()).sqrt();
        (((((C[0] * q + C[1]) * q + C[2]) * q + C[3]) * q + C[4]) * q + C[5])
            / ((((D[0] * q + D[1]) * q + D[2]) * q + D[3]) * q + 1.0)
    } else if p <= P_HIGH {
        let q = p - 0.5;
        let r = q * q;
        (((((A[0] * r + A[1]) * r + A[2]) * r + A[3]) * r + A[4]) * r + A[5]) * q
            / (((((B[0] * r + B[1]) * r + B[2]) * r + B[3]) * r + B[4]) * r + 1.0)
    } else {
        let q = (-2.0 * (1.0 - p).ln()).sqrt();
        -(((((C[0] * q + C[1]) * q + C[2]) * q + C[3]) * q + C[4]) * q + C[5])
            / ((((D[0] * q + D[1]) * q + D[2]) * q + D[3]) * q + 1.0)
    };
    z.is_finite().then_some(z)
}

pub fn eval_expr(expr: &Expr, vars: &BTreeMap<String, f64>) -> Option<f64> {
    let val = match expr {
        Expr::Num(n) => *n,
        Expr::Var(name) => {
            if let Some(&v) = vars.get(name) {
                v
            } else if let Some(&v) = vars.get(&name.to_ascii_lowercase()) {
                v
            } else if name.eq_ignore_ascii_case("pi") {
                std::f64::consts::PI
            } else if name.eq_ignore_ascii_case("e") {
                std::f64::consts::E
            } else {
                return None;
            }
        }
        Expr::Neg(inner) => -eval_expr(inner, vars)?,
        Expr::BinOp { op, lhs, rhs } => {
            let a = eval_expr(lhs, vars)?;
            let b = eval_expr(rhs, vars)?;
            match op {
                BinOp::Add => a + b,
                BinOp::Sub => a - b,
                BinOp::Mul => a * b,
                BinOp::Div => {
                    if b == 0.0 {
                        return None;
                    }
                    a / b
                }
                BinOp::Pow => a.powf(b),
            }
        }
        Expr::Call { name, args } => match (name.as_str(), args.len()) {
            ("log10", 1) => {
                let x = eval_expr(&args[0], vars)?;
                if x <= 0.0 {
                    return None;
                }
                x.log10()
            }
            ("ln" | "log", 1) => {
                let x = eval_expr(&args[0], vars)?;
                if x <= 0.0 {
                    return None;
                }
                x.ln()
            }
            ("log2", 1) => {
                let x = eval_expr(&args[0], vars)?;
                if x <= 0.0 {
                    return None;
                }
                x.log2()
            }
            ("exp", 1) => eval_expr(&args[0], vars)?.exp(),
            ("sqrt", 1) => {
                let x = eval_expr(&args[0], vars)?;
                if x < 0.0 {
                    return None;
                }
                x.sqrt()
            }
            ("abs", 1) => eval_expr(&args[0], vars)?.abs(),
            ("sin", 1) => eval_expr(&args[0], vars)?.sin(),
            ("cos", 1) => eval_expr(&args[0], vars)?.cos(),
            ("tan", 1) => eval_expr(&args[0], vars)?.tan(),
            ("round", 1) => eval_expr(&args[0], vars)?.round(),
            ("floor", 1) => eval_expr(&args[0], vars)?.floor(),
            ("ceil", 1) => eval_expr(&args[0], vars)?.ceil(),
            ("logit", 1) => {
                let p = eval_expr(&args[0], vars)?;
                if p <= 0.0 || p >= 1.0 {
                    return None;
                }
                (p / (1.0 - p)).ln()
            }
            ("probit", 1) => probit(eval_expr(&args[0], vars)?)?,
            ("pow", 2) => eval_expr(&args[0], vars)?.powf(eval_expr(&args[1], vars)?),
            ("min", 2) => eval_expr(&args[0], vars)?.min(eval_expr(&args[1], vars)?),
            ("max", 2) => eval_expr(&args[0], vars)?.max(eval_expr(&args[1], vars)?),
            _ => return None,
        },
    };
    val.is_finite().then_some(val)
}
