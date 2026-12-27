//! Just enough JSON to read a save: is it whole, and whose characters are in it?

#[derive(Debug, PartialEq)]
pub enum Json {
    /// Numbers, true, false and null: nobody asks for their value here
    Plain,
    Text(String),
    List(Vec<Json>),
    Object(Vec<(String, Json)>),
}

impl Json {
    pub fn parse(text: &str) -> Option<Json> {
        let mut p = Parser { s: text.as_bytes(), at: 0 };
        let value = p.value(0)?;
        p.space();
        (p.at == p.s.len()).then_some(value)
    }

    pub fn get(&self, key: &str) -> Option<&Json> {
        match self {
            Json::Object(o) => o.iter().find(|(k, _)| k == key).map(|(_, v)| v),
            _ => None,
        }
    }
}

struct Parser<'a> {
    s: &'a [u8],
    at: usize,
}

impl Parser<'_> {
    fn space(&mut self) {
        while self.s.get(self.at).is_some_and(|c| b" \t\r\n".contains(c)) {
            self.at += 1;
        }
    }

    /// The next character that is not a space, if it is `c`
    fn eat(&mut self, c: u8) -> bool {
        self.space();
        let found = self.s.get(self.at) == Some(&c);
        self.at += found as usize;
        found
    }

    fn value(&mut self, depth: u32) -> Option<Json> {
        if depth > 100 {
            return None;
        }
        self.space();
        match self.s.get(self.at)? {
            b'"' => self.text().map(Json::Text),
            b'[' => {
                self.at += 1;
                let mut list = Vec::new();
                if !self.eat(b']') {
                    loop {
                        list.push(self.value(depth + 1)?);
                        if self.eat(b']') {
                            break;
                        }
                        self.eat(b',').then_some(())?;
                    }
                }
                Some(Json::List(list))
            }
            b'{' => {
                self.at += 1;
                let mut object = Vec::new();
                if !self.eat(b'}') {
                    loop {
                        self.space();
                        let key = self.text()?;
                        self.eat(b':').then_some(())?;
                        object.push((key, self.value(depth + 1)?));
                        if self.eat(b'}') {
                            break;
                        }
                        self.eat(b',').then_some(())?;
                    }
                }
                Some(Json::Object(object))
            }
            _ => {
                let start = self.at;
                while self.s.get(self.at).is_some_and(|c| c.is_ascii_alphanumeric() || b"+-.".contains(c)) {
                    self.at += 1;
                }
                let word = std::str::from_utf8(&self.s[start..self.at]).ok()?;
                // Python also writes NaN and Infinity, which f64 knows
                (matches!(word, "true" | "false" | "null") || word.parse::<f64>().is_ok()).then_some(Json::Plain)
            }
        }
    }

    fn text(&mut self) -> Option<String> {
        if self.s.get(self.at) != Some(&b'"') {
            return None;
        }
        self.at += 1;
        let mut out = Vec::new();
        loop {
            let c = *self.s.get(self.at)?;
            self.at += 1;
            match c {
                b'"' => return String::from_utf8(out).ok(),
                b'\\' => {
                    let c = *self.s.get(self.at)?;
                    self.at += 1;
                    let c = match c {
                        b'"' | b'\\' | b'/' => c as char,
                        b'b' => '\u{8}',
                        b'f' => '\u{c}',
                        b'n' => '\n',
                        b'r' => '\r',
                        b't' => '\t',
                        b'u' => {
                            let mut units = vec![self.hex()?];
                            if (0xD800..0xDC00).contains(&units[0]) && self.s[self.at..].starts_with(b"\\u") {
                                self.at += 2;
                                units.push(self.hex()?);
                            }
                            out.extend(String::from_utf16_lossy(&units).bytes());
                            continue;
                        }
                        _ => return None,
                    };
                    out.extend(c.encode_utf8(&mut [0; 4]).bytes());
                }
                _ => out.push(c),
            }
        }
    }

    fn hex(&mut self) -> Option<u16> {
        let digits = self.s.get(self.at..self.at + 4)?;
        self.at += 4;
        digits.iter().all(u8::is_ascii_hexdigit).then_some(())?;
        u16::from_str_radix(std::str::from_utf8(digits).ok()?, 16).ok()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn what_python_writes_is_read() {
        let j = Json::parse("{\n \"a\": {\"1\": {\"name\": \"Ro\\u00f1o \\ud83d\\ude00 \\\"x\\\"\", \"n\": [1, -2.5e3, NaN, true, null]}}, \"b\": []}\n").unwrap();
        let one = j.get("a").and_then(|a| a.get("1")).unwrap();
        assert_eq!(one.get("name"), Some(&Json::Text("Roño 😀 \"x\"".into())));
        assert_eq!(j.get("b"), Some(&Json::List(vec![])));
    }

    #[test]
    fn a_broken_file_is_refused() {
        let deep = "[".repeat(100_000);
        for bad in
            ["", "{", "{\"a\": 1", "{\"a\" 1}", "{} x", "[1,]", "{\"a\": tru}", "\"\\u12", "\"\\ud800\\u1", "\0\0\0", &deep]
        {
            assert_eq!(Json::parse(bad), None, "{bad:.20}");
        }
    }
}
