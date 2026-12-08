use regex::{Captures, Regex};
use serde::Deserialize;
use std::sync::LazyLock;

/// Dictation-style spoken punctuation → real characters (runs before dictionary / corrections).
fn spoken_punct_rules() -> &'static [(Regex, &'static str)] {
    static RULES: LazyLock<Vec<(Regex, &'static str)>> = LazyLock::new(|| {
        let mut pairs: Vec<(&'static str, &'static str)> = vec![
            ("exclamation point", "!"),
            ("exclamation mark", "!"),
            ("question mark", "?"),
            ("inverted question mark", "¿"),
            ("inverted exclamation mark", "¡"),
            ("open double quotes", "\""),
            ("close double quotes", "\""),
            ("open double quote", "\""),
            ("close double quote", "\""),
            ("open quotes", "\""),
            ("close quotes", "\""),
            ("open quote", "\""),
            ("close quote", "\""),
            ("begin quote", "\""),
            ("end quote", "\""),
            ("double quote", "\""),
            ("open single quote", "'"),
            ("close single quote", "'"),
            ("single quote", "'"),
            ("apostrophe", "'"),
            ("new paragraph", "\n\n"),
            ("new line", "\n\n"),
            // Whisper often prints this as one word or hyphenated.
            ("line break", "\n\n"),
            ("new-line", "\n\n"),
            ("newline", "\n\n"),
            ("full stop", "."),
            ("full-stop", "."),
            ("fullstop", "."),
            ("semicolon", ";"),
            ("ellipsis", "…"),
            ("dot dot dot", "…"),
            ("period period", "…"),
            ("em dash", "—"),
            ("en dash", "–"),
            ("open parenthesis", "("),
            ("close parenthesis", ")"),
            ("open paren", "("),
            ("close paren", ")"),
            ("left parenthesis", "("),
            ("right parenthesis", ")"),
            ("open bracket", "["),
            ("close bracket", "]"),
            ("left bracket", "["),
            ("right bracket", "]"),
            ("open brace", "{"),
            ("close brace", "}"),
            ("left brace", "{"),
            ("right brace", "}"),
            ("ampersand", "&"),
            ("at sign", "@"),
            ("hash tag", "#"),
            ("hashtag", "#"),
            ("hash sign", "#"),
            ("percent sign", "%"),
            ("dollar sign", "$"),
            ("plus sign", "+"),
            ("equal sign", "="),
            ("equals sign", "="),
            ("slash", "/"),
            ("forward slash", "/"),
            ("backslash", "\\"),
            ("asterisk", "*"),
            ("underscore", "_"),
            ("pipe", "|"),
            ("tilde", "~"),
            ("caret", "^"),
            ("period", "."),
            ("comma", ","),
            ("coma", ","), // common ASR mishear of "comma"
            ("colon", ":"),
            ("hyphen", "-"),
        ];
        pairs.sort_by_key(|(phrase, _)| std::cmp::Reverse(phrase.len()));
        pairs
            .into_iter()
            .filter_map(|(phrase, rep)| {
                let pat = format!(r"(?i)\b{}\b", regex::escape(phrase));
                Regex::new(&pat).ok().map(|re| (re, rep))
            })
            .collect()
    });
    RULES.as_slice()
}

/// Bare "dot" → `.` only when not glued into emails/URLs/filenames.
fn apply_safe_dot_command(s: &str) -> String {
    static RE: LazyLock<Option<Regex>> =
        LazyLock::new(|| Regex::new(r"(?i)\bdot\b").ok());
    let Some(re) = RE.as_ref() else {
        return s.to_string();
    };
    let mut out = String::with_capacity(s.len());
    let mut last = 0;
    for m in re.find_iter(s) {
        let start = m.start();
        let end = m.end();
        let before_ok = start == 0
            || !s[..start]
                .chars()
                .next_back()
                .is_some_and(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '/' | '@' | '_'));
        let after_ok = end >= s.len()
            || !s[end..]
                .chars()
                .next()
                .is_some_and(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '/' | '@' | '_'));
        out.push_str(&s[last..start]);
        if before_ok && after_ok {
            out.push('.');
        } else {
            out.push_str(m.as_str());
        }
        last = end;
    }
    out.push_str(&s[last..]);
    out
}

/// Private-use characters interpreted by `paste.rs` as key clicks (not pasted as text).
/// Keep codepoints in sync with `paste::KEY_SENTINEL_*`.
pub(crate) const KEY_SENTINEL_ENTER: &str = "\u{E090}";
pub(crate) const KEY_SENTINEL_CAPS_LOCK: &str = "\u{E091}";
pub(crate) const KEY_SENTINEL_TAB: &str = "\u{E092}";
pub(crate) const KEY_SENTINEL_ESCAPE: &str = "\u{E093}";
pub(crate) const KEY_SENTINEL_BACKSPACE: &str = "\u{E094}";

/// Spoken key commands → sentinels (`\s+` so ASR spacing variants still match).
fn spoken_key_rules() -> &'static [(Regex, &'static str)] {
    static RULES: LazyLock<Vec<(Regex, &'static str)>> = LazyLock::new(|| {
        let mut pairs: Vec<(&'static str, &'static str)> = vec![
            (r"(?i)\bpress\s+caps\s+lock\b", KEY_SENTINEL_CAPS_LOCK),
            (r"(?i)\bhit\s+caps\s+lock\b", KEY_SENTINEL_CAPS_LOCK),
            (r"(?i)\bpress\s+capslock\b", KEY_SENTINEL_CAPS_LOCK),
            (r"(?i)\bhit\s+capslock\b", KEY_SENTINEL_CAPS_LOCK),
            (r"(?i)\bpress\s+backspace\b", KEY_SENTINEL_BACKSPACE),
            (r"(?i)\bhit\s+backspace\b", KEY_SENTINEL_BACKSPACE),
            (r"(?i)\bpress\s+escape\b", KEY_SENTINEL_ESCAPE),
            (r"(?i)\bhit\s+escape\b", KEY_SENTINEL_ESCAPE),
            (r"(?i)\bpress\s+esc\b", KEY_SENTINEL_ESCAPE),
            (r"(?i)\bhit\s+esc\b", KEY_SENTINEL_ESCAPE),
            (r"(?i)\bpress\s+return\b", KEY_SENTINEL_ENTER),
            (r"(?i)\bhit\s+return\b", KEY_SENTINEL_ENTER),
            (r"(?i)\bpress\s+enter\b", KEY_SENTINEL_ENTER),
            (r"(?i)\bhit\s+enter\b", KEY_SENTINEL_ENTER),
            (r"(?i)\bpress\s+tab\b", KEY_SENTINEL_TAB),
            (r"(?i)\bhit\s+tab\b", KEY_SENTINEL_TAB),
        ];
        pairs.sort_by_key(|(pat, _)| std::cmp::Reverse(pat.len()));
        pairs
            .into_iter()
            .filter_map(|(pat, rep)| Regex::new(pat).ok().map(|re| (re, rep)))
            .collect()
    });
    RULES.as_slice()
}

pub fn apply_spoken_punctuation(text: &str) -> String {
    let mut s = text.to_string();
    for (re, rep) in spoken_punct_rules() {
        s = re.replace_all(&s, *rep).into_owned();
    }
    s = apply_safe_dot_command(&s);
    s = normalize_after_spoken_punct(&s);
    for (re, rep) in spoken_key_rules() {
        s = re.replace_all(&s, *rep).into_owned();
    }
    repair_asr_punctuation(&s)
}

/// Uppercase the first letter of the utterance and after `.?!` / paragraph breaks.
/// Skips private-use key sentinels. Does not force-cap already-uppercase letters.
pub fn capitalize_sentences(text: &str) -> String {
    let chars: Vec<char> = text.chars().collect();
    let mut out = String::with_capacity(text.len());
    let mut capitalize_next = true;
    let mut i = 0;
    while i < chars.len() {
        let c = chars[i];
        // Private-use key sentinels — pass through, keep capitalize state.
        if ('\u{E090}'..='\u{E094}').contains(&c) {
            out.push(c);
            i += 1;
            continue;
        }
        if c == '\n' {
            out.push(c);
            // Paragraph / line break starts a new sentence.
            if i + 1 < chars.len() && chars[i + 1] == '\n' {
                capitalize_next = true;
            } else {
                capitalize_next = true;
            }
            i += 1;
            continue;
        }
        if matches!(c, '.' | '?' | '!') {
            out.push(c);
            capitalize_next = true;
            i += 1;
            continue;
        }
        if c.is_whitespace() {
            out.push(c);
            i += 1;
            continue;
        }
        // Opening quote / paren before the sentence word: keep and capitalize after.
        if matches!(c, '"' | '\'' | '(' | '[' | '{' | '¿' | '¡') && capitalize_next {
            out.push(c);
            i += 1;
            continue;
        }
        if capitalize_next && c.is_alphabetic() {
            for u in c.to_uppercase() {
                out.push(u);
            }
            capitalize_next = false;
            i += 1;
            continue;
        }
        if c.is_alphabetic() || c.is_ascii_digit() {
            capitalize_next = false;
        }
        out.push(c);
        i += 1;
    }
    out
}

/// True when multi-word text has almost no sentence terminators (Whisper no-punct mode).
pub fn looks_underpunctuated(text: &str) -> bool {
    let letters = text.chars().filter(|c| c.is_alphabetic()).count();
    if letters < 12 {
        return false;
    }
    let words = text.split_whitespace().filter(|w| !w.is_empty()).count();
    if words < 4 {
        return false;
    }
    let terminators = text.chars().filter(|c| matches!(c, '.' | '?' | '!' | '…')).count();
    // Fewer than one terminator per ~28 letters, or zero on a longer phrase.
    terminators == 0 || (letters as f32 / terminators.max(1) as f32) > 28.0
}

/// Collapse `,,`, `, ,`, etc. (Whisper comma + spoken "comma", or ASR stutter).
fn collapse_comma_runs(s: &str) -> String {
    let Ok(re) = Regex::new(r",\s*(?:,\s*)+") else {
        return s.to_string();
    };
    let mut out = s.to_string();
    for _ in 0..16 {
        let n = re.replace_all(&out, ", ").into_owned();
        if n == out {
            break;
        }
        out = n;
    }
    out
}

/// Normalize ASCII `"` spacing with open/close parity.
/// Opening: `end."Word` / `said " hi` → `end. "Word` / `said "hi` (space before, not after).
/// Closing: `word "` → `word"`. Digit+`"` (inches) is left alone and does not toggle parity.
fn normalize_ascii_quote_spacing(s: &str) -> String {
    let chars: Vec<char> = s.chars().collect();
    let mut out = String::with_capacity(s.len());
    let mut open = false;
    let mut i = 0;
    while i < chars.len() {
        if chars[i] != '"' {
            out.push(chars[i]);
            i += 1;
            continue;
        }

        // Feet/inches: `6"` — not a dialogue quote.
        if out.chars().last().is_some_and(|c| c.is_ascii_digit()) {
            out.push('"');
            i += 1;
            continue;
        }

        if !open {
            while out.ends_with(|c: char| c.is_whitespace()) {
                out.pop();
            }
            if let Some(prev) = out.chars().last() {
                // Space before opening quote after a sentence end or word (`said "`).
                // Stay flush after opening brackets / dashes.
                if !matches!(prev, '(' | '[' | '{' | '/' | '—' | '–') {
                    out.push(' ');
                }
            }
            out.push('"');
            let mut j = i + 1;
            while j < chars.len() && chars[j].is_whitespace() {
                j += 1;
            }
            // Keep `" . word"` (spoken period after open quotes); otherwise glue `"word`.
            if j < chars.len() && matches!(chars[j], '.' | '!' | '?') && j > i + 1 {
                out.push(' ');
                i = j;
            } else {
                i = j;
            }
            open = true;
        } else {
            while out.ends_with(|c: char| c.is_whitespace()) {
                out.pop();
            }
            out.push('"');
            i += 1;
            open = false;
        }
    }
    out
}

/// `she` / `He` / `Vivian` look like dialogue tags; `and` / `walking` are sentence continuations.
fn quote_followon_is_dialogue_tag(word: &str) -> bool {
    if word.is_empty() {
        return false;
    }
    let lower = word.to_ascii_lowercase();
    matches!(
        lower.as_str(),
        "he" | "she" | "i" | "we" | "they" | "it" | "someone" | "somebody"
    ) || word
        .chars()
        .next()
        .is_some_and(|c| c.is_uppercase())
}

/// Whisper often emits `.` right after `"` when the user pauses during “open quotes”.
/// Strip it before alphabetic text; keep intentional `" . word"` (space between quote and `.`).
fn strip_asr_period_after_open_quote(s: &str) -> String {
    let chars: Vec<char> = s.chars().collect();
    let mut out = String::with_capacity(s.len());
    let mut i = 0;
    while i < chars.len() {
        if chars[i] == '"' && i + 1 < chars.len() && chars[i + 1] == '.' {
            let mut j = i + 2;
            while j < chars.len() && chars[j].is_whitespace() {
                j += 1;
            }
            if j < chars.len() && chars[j].is_alphabetic() {
                out.push('"');
                out.push(' ');
                i = j;
                continue;
            }
        }
        out.push(chars[i]);
        i += 1;
    }
    out
}

/// Tighten typical ASR spacing around punctuation after phrase replacement.
fn normalize_after_spoken_punct(s: &str) -> String {
    let mut out = collapse_comma_runs(s);
    // Sentence end: keep one space after so the next word isn't glued (e.g. "Hello. how").
    // Do not use `\S` here: `"` counts as non-whitespace, so `" . word"` would wrongly become
    // `"." word"` after open-quote / close-quote commands (same for comma before attribution).
    let Ok(re_sent) = Regex::new(r#"([^\s"])\s+([.!?])\s*"#) else {
        return out;
    };
    out = re_sent.replace_all(&out, "$1$2 ").into_owned();
    // Do not anchor on comma or quote: `, ,` / `" ,` would glue wrongly (`",` before repair).
    let Ok(re_comma) = Regex::new(r#"([^\s,\"])\s+,\s*"#) else {
        return out;
    };
    out = re_comma.replace_all(&out, "$1, ").into_owned();
    let Ok(re_semi) = Regex::new(r"(\S)\s+;\s*") else {
        return out;
    };
    out = re_semi.replace_all(&out, "$1; ").into_owned();
    let Ok(re_colon) = Regex::new(r"(\S)\s+:\s*") else {
        return out;
    };
    out = re_colon.replace_all(&out, "$1: ").into_owned();
    // Opening: space before (`. "Word`); closing: no space before (`word"`).
    out = normalize_ascii_quote_spacing(&out);
    let Ok(re_spaces) = Regex::new(r"[ \t\f\v]{2,}") else {
        return out;
    };
    out = re_spaces.replace_all(&out, " ").into_owned();
    collapse_comma_runs(&out)
}

/// Closed-class / clause-internal words that almost never end a sentence.
/// A period after these is usually Whisper treating a mid-thought pause as a sentence break.
fn word_rarely_ends_sentence(word: &str) -> bool {
    matches!(
        word.to_ascii_lowercase().as_str(),
        "a" | "an"
            | "the"
            | "my"
            | "your"
            | "his"
            | "her"
            | "their"
            | "our"
            | "its"
            | "this"
            | "these"
            | "those"
            | "every"
            | "each"
            | "some"
            | "any"
            | "no"
            | "to"
            | "of"
            | "for"
            | "with"
            | "in"
            | "on"
            | "at"
            | "from"
            | "by"
            | "into"
            | "onto"
            | "about"
            | "upon"
            | "under"
            | "over"
            | "between"
            | "among"
            | "through"
            | "without"
            | "within"
            | "across"
            | "against"
            | "toward"
            | "towards"
            | "during"
            | "before"
            | "after"
            | "despite"
            | "except"
            | "including"
            | "via"
            | "per"
            | "than"
            | "like"
            | "and"
            | "or"
            | "but"
            | "nor"
            | "if"
            | "when"
            | "while"
            | "because"
            | "although"
            | "though"
            | "whether"
            | "unless"
            | "until"
            | "since"
            | "as"
            | "that"
            | "which"
            | "who"
            | "whom"
            | "whose"
    )
}

fn decapitalize_word(word: &str) -> String {
    let mut chars = word.chars();
    match chars.next() {
        Some(c) => format!("{}{}", c.to_lowercase(), chars.as_str()),
        None => String::new(),
    }
}

/// Drop false sentence ends after unfinished clause words (`about the. Project` → `about the project`).
fn soften_mid_pause_periods(s: &str) -> String {
    let Ok(re) = Regex::new(r"\b([A-Za-z']+)\.\s+([A-Za-z][A-Za-z']*)") else {
        return s.to_string();
    };
    re.replace_all(s, |caps: &Captures| {
        let prev = caps.get(1).unwrap().as_str();
        let next = caps.get(2).unwrap().as_str();
        if word_rarely_ends_sentence(prev) {
            format!("{prev} {}", decapitalize_word(next))
        } else {
            caps.get(0).unwrap().as_str().to_string()
        }
    })
    .into_owned()
}

/// Fix collisions when spoken punctuation and Whisper both insert marks (e.g. `leave,", Kane`, `.. .`).
pub(crate) fn repair_asr_punctuation(s: &str) -> String {
    let mut out = collapse_comma_runs(s);
    // Whisper sometimes prepends sentence punctuation before a spoken punctuation token
    // at utterance start: `. (` -> `(`, `. ,` -> `,`.
    // Quote is special: `. " Oh"` must become `"Oh …"` not `" Oh …"` (stray space after `"`).
    if let Ok(re) = Regex::new(r#"(?m)^\s*[.?!;:]+\s+" ?"#) {
        out = re.replace_all(&out, "\"").into_owned();
    }
    if let Ok(re) = Regex::new(r#"(?m)^\s*[.?!;:]+\s+(,|\(|\[|\{|¿|¡|\.|!|\?|;|:)"#) {
        out = re.replace_all(&out, "${1}").into_owned();
    }
    // Whisper treats pause after spoken "open quotes" like sentence end and emits `.` right after
    // the opening `"` (e.g. `moment, ".` or `said ". Hello`). Drop that false boundary — but keep
    // intentional `" . word"` where the user spoke "period" (space between `"` and `.`).
    if let Ok(re) = Regex::new(r#"(,\s*)"\."#) {
        out = re.replace_all(&out, "${1}\"").into_owned();
    }
    out = strip_asr_period_after_open_quote(&out);
    // `smirked.", he` — pause + spoken "comma" after close quotes when the sentence already ended
    // inside the quotes (`. "`, `? "`, `! "`): drop the stray comma and capitalize the next sentence.
    if let Ok(re) = Regex::new(r#"([\.\?!])\"\s*,\s+([a-z])([a-z']*)"#) {
        out = re
            .replace_all(&out, |caps: &Captures| {
                let punct = caps.get(1).unwrap().as_str();
                let upper = caps
                    .get(2)
                    .unwrap()
                    .as_str()
                    .chars()
                    .next()
                    .unwrap()
                    .to_uppercase()
                    .collect::<String>();
                let rest = caps.get(3).map(|m| m.as_str()).unwrap_or("");
                format!("{punct}\" {upper}{rest}")
            })
            .into_owned();
    }
    // Utterance starts like `.\" . It` (junk boundary + second ASR period): `.\" . ` → `\" `
    if let Ok(re) = Regex::new(r#"(?m)^\."\s+\."#) {
        out = re.replace_all(&out, "\" ").into_owned();
    }
    // leave,", Kane said → leave," Kane said (comma belongs inside the closing quote for attribution)
    if let Ok(re) = Regex::new(r#"([A-Za-z']+),\s*"\s*,\s+([A-Z][a-z]*)"#) {
        out = re.replace_all(&out, "${1},\" ${2}").into_owned();
    }
    // Same after ? or ! before dialogue tag
    if let Ok(re) = Regex::new(r#"([?!]),\s*"\s*,\s+([A-Z][a-z]*)"#) {
        out = re.replace_all(&out, "${1},\" ${2}").into_owned();
    }
    // Stuttered periods / spaced dots (Whisper + spoken "period"): vampire.. . → vampire.
    if let Ok(re) = Regex::new(r"\.(?:\s*\.)+") {
        out = re.replace_all(&out, ".").into_owned();
    }
    // Optional space between two periods that survived: . . → .
    if let Ok(re) = Regex::new(r"\.\s+\.") {
        out = re.replace_all(&out, ".").into_owned();
    }
    // Whisper often ends questions with ? while spoken "question mark" adds another; normalize
    // also pulls `? ?` → `??`. Same pattern for exclamation.
    if let Ok(re) = Regex::new(r"\?(?:\s*\?)+") {
        out = re.replace_all(&out, "?").into_owned();
    }
    if let Ok(re) = Regex::new(r"\!(?:\s*\!)+") {
        out = re.replace_all(&out, "!").into_owned();
    }
    // Period glued to comma (often duplicate sentence boundary): ., → .
    if let Ok(re) = Regex::new(r"\.,\s*") {
        out = re.replace_all(&out, ". ").into_owned();
    }
    // Comma then period with only space: , . → .
    if let Ok(re) = Regex::new(r",\s+\.") {
        out = re.replace_all(&out, ".").into_owned();
    }
    // Whisper outputs closing dialogue as …," then a duplicate spoken "period" becomes space-dot
    // before the tag: `…to," . Vivian` → `…to," Vivian`. Same when the quote ends with a period
    // inside: `"Stop." . She` → `"Stop." She`.
    if let Ok(re) = Regex::new(r#"(?i)(,|\.)\s*"\s+\.\s+([A-Za-z])"#) {
        out = re.replace_all(&out, "${1}\" ${2}").into_owned();
    }
    // Pause after spoken "close quotes": ASR often puts comma/period *outside* the closing mark.
    // Dialogue tags (`"Hi" , she` / `"Hi", She`) → comma inside (`"Hi," she`).
    // Sentence continuation (`"Hi", and` / `"Hi", walking`) → drop the stray comma.
    // Skip when the char before the quote is a digit (`6" ,` inches).
    if let Ok(re) = Regex::new(r#"([^0-9\s])\s*"\s*,\s+([A-Za-z][A-Za-z']*)"#) {
        out = re
            .replace_all(&out, |caps: &Captures| {
                let before = caps.get(1).unwrap().as_str();
                let word = caps.get(2).unwrap().as_str();
                if quote_followon_is_dialogue_tag(word) {
                    format!("{before},\" {word}")
                } else {
                    format!("{before}\" {word}")
                }
            })
            .into_owned();
    }
    if let Ok(re) = Regex::new(r#"([^0-9\s])\s*"\s+\.\s+([A-Za-z])"#) {
        out = re.replace_all(&out, "${1}\" ${2}").into_owned();
    }
    if let Ok(re) = Regex::new(r"[ \t\f\v]{2,}") {
        out = re.replace_all(&out, " ").into_owned();
    }
    out = soften_mid_pause_periods(&out);
    collapse_comma_runs(&out)
}

#[derive(Debug, Deserialize)]
struct ToneFile {
    name: String,
    rules: Vec<ToneRule>,
}

#[derive(Debug, Deserialize)]
struct ToneRule {
    pattern: String,
    replace: String,
}

pub fn apply_corrections(text: &str, pairs: &[(String, String, i64)]) -> String {
    let mut out = text.to_string();
    for (from, to, _) in pairs {
        if from.is_empty() {
            continue;
        }
        out = out.replace(from, to);
    }
    out
}

pub fn apply_dictionary(
    text: &str,
    entries: &[(String, String, String, i64)],
) -> String {
    let mut out = text.to_string();
    for (term, replacement, scope, _) in entries {
        if term.is_empty() {
            continue;
        }
        // Recognition-hint entries often leave replacement empty. Prefer the term's
        // spelling/casing instead of deleting the match (empty replace_all).
        let preferred = if replacement.trim().is_empty() {
            term.as_str()
        } else {
            replacement.as_str()
        };
        match scope.as_str() {
            "phrase" => {
                // Case-insensitive phrase replace → preferred form.
                let pat = format!("(?i){}", regex::escape(term));
                if let Ok(re) = Regex::new(&pat) {
                    out = re.replace_all(&out, preferred).into_owned();
                }
            }
            _ => {
                let pat = format!(r"(?i)\b{}\b", regex::escape(term));
                if let Ok(re) = Regex::new(&pat) {
                    out = re.replace_all(&out, preferred).into_owned();
                }
            }
        }
    }
    out
}

pub fn apply_tone(text: &str, preset: &str, tone_dir: &std::path::Path) -> String {
    let path = tone_dir.join(format!("{preset}.yaml"));
    if !path.exists() {
        return text.to_string();
    }
    let raw = match std::fs::read_to_string(&path) {
        Ok(s) => s,
        Err(_) => return text.to_string(),
    };
    let tone: ToneFile = match serde_yaml::from_str(&raw) {
        Ok(t) => t,
        Err(_) => return text.to_string(),
    };
    let mut out = text.to_string();
    drop(tone.name);
    for rule in tone.rules {
        if let Ok(re) = Regex::new(&rule.pattern) {
            out = re.replace_all(&out, rule.replace.as_str()).into_owned();
        }
    }
    out
}

pub fn pipeline(
    text: &str,
    corrections: &[(String, String, i64)],
    dictionary: &[(String, String, String, i64)],
    tone_preset: &str,
    tone_dir: &std::path::Path,
) -> String {
    let mut s = text.to_string();
    s = apply_spoken_punctuation(&s);
    s = apply_corrections(&s, corrections);
    s = apply_dictionary(&s, dictionary);
    s = capitalize_sentences(&s);
    s = apply_tone(&s, tone_preset, tone_dir);
    s
}

/// Spoken punct + corrections + dictionary (before optional grammar restore).
pub fn pipeline_before_restore(
    text: &str,
    corrections: &[(String, String, i64)],
    dictionary: &[(String, String, String, i64)],
) -> String {
    let mut s = text.to_string();
    s = apply_spoken_punctuation(&s);
    s = apply_corrections(&s, corrections);
    s = apply_dictionary(&s, dictionary);
    s
}

/// Capitalize sentences + tone (after optional grammar restore).
pub fn pipeline_after_restore(
    text: &str,
    tone_preset: &str,
    tone_dir: &std::path::Path,
) -> String {
    let mut s = capitalize_sentences(text);
    s = apply_tone(&s, tone_preset, tone_dir);
    s
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;
    use std::path::PathBuf;

    #[test]
    fn corrections_order() {
        let pairs = vec![
            ("foo bar".to_string(), "baz".to_string(), 0),
            ("foo".to_string(), "x".to_string(), 0),
        ];
        let out = apply_corrections("foo bar", &pairs);
        assert_eq!(out, "baz");
    }

    #[test]
    fn dictionary_word_boundary() {
        let e = vec![("cat".to_string(), "dog".to_string(), "word".to_string(), 0)];
        assert_eq!(apply_dictionary("The cat sat.", &e), "The dog sat.");
        assert_eq!(apply_dictionary("The catfish.", &e), "The catfish.");
    }

    #[test]
    fn dictionary_hint_only_prefers_term_casing() {
        let e = vec![(
            "Yapper".to_string(),
            String::new(),
            "word".to_string(),
            10,
        )];
        assert_eq!(apply_dictionary("try yapper next", &e), "try Yapper next");
        assert_eq!(apply_dictionary("Yapper already", &e), "Yapper already");
    }

    #[test]
    fn tone_from_temp_yaml() {
        let dir = std::env::temp_dir().join("yapper_tone_test");
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let mut f = std::fs::File::create(dir.join("minimal.yaml")).unwrap();
        writeln!(
            f,
            r"name: Minimal
rules:
  - pattern: '!'
    replace: '.'
"
        )
        .unwrap();
        assert_eq!(apply_tone("Hi!", "minimal", &dir), "Hi.");
    }

    #[test]
    fn bundled_tone_presets_change_output() {
        let dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("resources/tones");
        assert_eq!(apply_tone("Wow!!!", "minimal", &dir), "Wow.");
        assert_eq!(apply_tone("Wow!!!", "standard", &dir), "Wow!");
        assert_eq!(apply_tone("Wait—then…go!!", "expressive", &dir), "Wait — then … go!");
    }

    #[test]
    fn spoken_punct_period_comma_quotes() {
        assert_eq!(
            apply_spoken_punctuation("Hello period how are you comma fine"),
            "Hello. how are you, fine"
        );
        assert_eq!(
            capitalize_sentences(&apply_spoken_punctuation(
                "Hello period how are you comma fine"
            )),
            "Hello. How are you, fine"
        );
        let o = apply_spoken_punctuation("He said open quotes hello close quotes");
        assert!(o.contains('"'));
        assert!(o.contains("hello"));
    }

    #[test]
    fn spoken_punct_aliases_and_safe_dot() {
        assert_eq!(
            apply_spoken_punctuation("Done fullstop Next"),
            "Done. Next"
        );
        assert_eq!(
            apply_spoken_punctuation("Done full-stop Next"),
            "Done. Next"
        );
        assert_eq!(
            apply_spoken_punctuation("list coma item"),
            "list, item"
        );
        assert_eq!(
            apply_spoken_punctuation("wait period period more"),
            "wait … more"
        );
        assert_eq!(
            apply_spoken_punctuation("end dot Next"),
            "end. Next"
        );
        // Do not rewrite "dot" inside email-like tokens (dot between dots).
        assert_eq!(
            apply_spoken_punctuation("name.dot.com"),
            "name.dot.com"
        );
        let o = apply_spoken_punctuation("open single quote hi close single quote");
        assert!(o.contains('\''), "expected single quotes: {o:?}");
    }

    #[test]
    fn capitalize_sentences_basic() {
        assert_eq!(
            capitalize_sentences("hello. how are you? fine! ok"),
            "Hello. How are you? Fine! Ok"
        );
        assert_eq!(
            capitalize_sentences("first\n\nsecond"),
            "First\n\nSecond"
        );
        assert_eq!(
            capitalize_sentences(r#"he said "hello there""#),
            r#"He said "hello there""#
        );
    }

    #[test]
    fn looks_underpunctuated_heuristic() {
        assert!(looks_underpunctuated(
            "hello welcome this is clear punctuated english without any marks"
        ));
        assert!(!looks_underpunctuated("Hello, welcome. This is clear."));
        assert!(!looks_underpunctuated("hi"));
    }

    #[test]
    fn soften_mid_pause_period_after_unfinished_word() {
        assert_eq!(
            soften_mid_pause_periods("I was thinking about the. Project today"),
            "I was thinking about the project today"
        );
        assert_eq!(
            soften_mid_pause_periods("She wanted to. Go home"),
            "She wanted to go home"
        );
        // Real sentence end after a content word — keep the period.
        assert_eq!(
            soften_mid_pause_periods("I went home. Project started later"),
            "I went home. Project started later"
        );
        // Abbreviations like Dr. should not demote.
        assert_eq!(
            soften_mid_pause_periods("I spoke to Dr. Smith yesterday"),
            "I spoke to Dr. Smith yesterday"
        );
    }

    #[test]
    fn repair_applies_mid_pause_soften() {
        assert_eq!(
            repair_asr_punctuation("waiting for the. Answer"),
            "waiting for the answer"
        );
    }

    #[test]
    fn spoken_punct_new_paragraph() {
        for phrase in [
            "new paragraph",
            "new line",
            "line break",
            "new-line",
            "newline",
        ] {
            let o = apply_spoken_punctuation(&format!("First line {phrase} Second"));
            assert!(o.contains("\n\n"), "expected double newline for {phrase}");
            assert!(o.contains("Second"));
            let capped = capitalize_sentences(&o);
            assert!(
                capped.contains("Second"),
                "paragraph second sentence present: {capped:?}"
            );
            // Space after `\n\n` is fine; next letter must be capitalized.
            let after_break = capped.split("\n\n").nth(1).unwrap_or("");
            let first_letter = after_break.chars().find(|c| c.is_alphabetic());
            assert_eq!(
                first_letter,
                Some('S'),
                "expected capitalize after paragraph for {phrase}: {capped:?}"
            );
        }
    }

    #[test]
    fn spoken_key_commands() {
        assert!(apply_spoken_punctuation("ok press enter").contains(KEY_SENTINEL_ENTER));
        assert!(apply_spoken_punctuation("hit return now").contains(KEY_SENTINEL_ENTER));
        assert!(apply_spoken_punctuation("hit caps lock").contains(KEY_SENTINEL_CAPS_LOCK));
        assert!(apply_spoken_punctuation("press capslock").contains(KEY_SENTINEL_CAPS_LOCK));
        assert!(apply_spoken_punctuation("press tab").contains(KEY_SENTINEL_TAB));
        assert!(apply_spoken_punctuation("hit esc").contains(KEY_SENTINEL_ESCAPE));
        assert!(apply_spoken_punctuation("press backspace").contains(KEY_SENTINEL_BACKSPACE));
        let o = apply_spoken_punctuation("before press enter after");
        assert!(o.contains("before") && o.contains("after"));
        assert!(!o.contains("press"));
    }

    #[test]
    fn repair_dialogue_comma_quote() {
        assert_eq!(
            repair_asr_punctuation(r#"leave,", Kane said"#),
            r#"leave," Kane said"#
        );
    }

    #[test]
    fn repair_stutter_periods() {
        assert_eq!(repair_asr_punctuation("vampire.. . Only"), "vampire. Only");
        assert_eq!(repair_asr_punctuation("end. . Start"), "end. Start");
    }

    #[test]
    fn repair_stutter_question_exclamation() {
        assert_eq!(repair_asr_punctuation("really??"), "really?");
        assert_eq!(repair_asr_punctuation("really? ?"), "really?");
        assert_eq!(repair_asr_punctuation("no way!!"), "no way!");
        assert_eq!(repair_asr_punctuation("no way! !"), "no way!");
    }

    #[test]
    fn spoken_question_mark_after_whisper_question() {
        assert_eq!(
            apply_spoken_punctuation("really? question mark"),
            "really? "
        );
    }

    #[test]
    fn repair_double_comma_after_quote() {
        // Collapse `,,` then place the dialogue comma inside the closing quote.
        assert_eq!(
            repair_asr_punctuation(r#""Hi",, she said"#),
            r#""Hi," she said"#
        );
    }

    #[test]
    fn collapse_comma_runs_fiction_style_lists() {
        let s = "Ciri nodded furiously,, Oh, the things she wanted to do,, the promise";
        assert_eq!(
            collapse_comma_runs(s),
            "Ciri nodded furiously, Oh, the things she wanted to do, the promise"
        );
    }

    #[test]
    fn spoken_comma_after_whisper_comma_does_not_double() {
        assert_eq!(
            apply_spoken_punctuation("furiously, comma Oh the things"),
            "furiously, Oh the things"
        );
        assert_eq!(
            apply_spoken_punctuation("furiously , comma Oh"),
            "furiously, Oh"
        );
    }

    #[test]
    fn repair_pause_punctuation_after_close_quote() {
        assert_eq!(
            repair_asr_punctuation(r#"She said "Hi" , she left"#),
            r#"She said "Hi," she left"#
        );
        assert_eq!(
            repair_asr_punctuation(r#"She said "Hi" . She left"#),
            r#"She said "Hi" She left"#
        );
        assert_eq!(
            repair_asr_punctuation(r#"about 6" , wide"#),
            r#"about 6" , wide"#
        );
        // ASR pause comma while continuing the sentence — drop it (don't leave `",`).
        assert_eq!(
            repair_asr_punctuation(r#"He said "hello", and left"#),
            r#"He said "hello" and left"#
        );
        assert_eq!(
            repair_asr_punctuation(r#"He said "hello" , walking on"#),
            r#"He said "hello" walking on"#
        );
    }

    #[test]
    fn apply_spoken_close_quotes_then_comma_phrase() {
        let o = apply_spoken_punctuation(r#"word close quotes comma she said"#);
        assert!(
            o.contains(",\" she") || o.contains(",\"she"),
            "expected dialogue comma inside closing quote: {o:?}"
        );
        assert!(!o.contains("\" ,"), "comma should not float outside quotes: {o:?}");
        assert!(!o.contains("\","), "comma should not sit after closing quote: {o:?}");
    }

    #[test]
    fn spoken_open_quote_after_period_keeps_leading_space() {
        let o = apply_spoken_punctuation(
            "That was the end period open quote Hello there close quote",
        );
        assert!(
            o.contains(". \""),
            "expected space between sentence end and opening quote: {o:?}"
        );
        assert!(
            !o.contains(".\""),
            "opening quote must not glue to the period: {o:?}"
        );
        assert!(
            o.contains("\"Hello") || o.contains("\"hello"),
            "quoted text should follow the opening quote without a leading space: {o:?}"
        );
    }

    #[test]
    fn repair_duplicate_period_after_closing_quote() {
        assert_eq!(
            repair_asr_punctuation(r#""So that's it," . Vivian said"#),
            r#""So that's it," Vivian said"#
        );
        assert_eq!(
            repair_asr_punctuation(r#""Stop." . She nodded"#),
            r#""Stop." She nodded"#
        );
    }

    #[test]
    fn spoken_open_quotes_drops_leading_period_artifact() {
        let o = apply_spoken_punctuation(r#"period open quotes Oh gods comma close quotes"#);
        assert!(
            !o.trim_start().starts_with(". \""),
            "unexpected leading period before opening quote: {o:?}"
        );
        assert!(
            o.contains(r#""Oh gods,"#),
            "expected quoted phrase to remain intact: {o:?}"
        );
    }

    #[test]
    fn spoken_open_paren_drops_leading_period_artifact() {
        let o = apply_spoken_punctuation("period open parenthesis test close parenthesis");
        assert!(
            !o.trim_start().starts_with(". ("),
            "unexpected leading period before open paren: {o:?}"
        );
        assert!(o.trim_start().starts_with('('), "expected utterance to start with (: {o:?}");
    }

    #[test]
    fn spoken_period_inside_quotes_does_not_glue_to_quote_mark() {
        let o = apply_spoken_punctuation("open quotes period Oh gods close quotes");
        assert!(
            !o.contains("\"."),
            "sentence tighten must not treat \" as word char before period: {o:?}"
        );
    }

    #[test]
    fn repair_asr_false_period_after_open_quote_after_comma() {
        assert_eq!(
            repair_asr_punctuation(r#"moment, ". next"#),
            r#"moment, " next"#
        );
    }

    #[test]
    fn repair_asr_false_period_after_open_quote_before_word() {
        assert_eq!(
            repair_asr_punctuation(r#"she said ". Hello"#),
            r#"she said " Hello"#
        );
    }

    #[test]
    fn repair_asr_utterance_start_period_quote_period() {
        assert_eq!(
            repair_asr_punctuation(r#"." . It was"#),
            r#"" It was"#
        );
    }

    #[test]
    fn repair_asr_comma_open_quote_false_period_like_dictation() {
        let s = r#"It was just really intense there for a moment, ". more"#;
        let o = repair_asr_punctuation(s);
        assert!(
            !o.contains(", \"."),
            "ASR should not leave comma–quote–period before more text: {o:?}"
        );
    }

    #[test]
    fn repair_stray_comma_after_sentence_end_inside_quotes() {
        assert_eq!(
            repair_asr_punctuation(r#"She smirked.", he bet"#),
            r#"She smirked." He bet"#
        );
    }

}
