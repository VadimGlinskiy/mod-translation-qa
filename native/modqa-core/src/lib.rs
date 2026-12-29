use pyo3::prelude::*;
use std::collections::HashMap;

/// Count non-overlapping occurrences of `needle` inside `haystack`.
#[pyfunction]
#[pyo3(signature = (haystack, needle, case_sensitive = true))]
fn fast_search_count(haystack: &str, needle: &str, case_sensitive: bool) -> usize {
    if needle.is_empty() {
        return 0;
    }
    if case_sensitive {
        haystack.matches(needle).count()
    } else {
        let h = haystack.to_lowercase();
        let n = needle.to_lowercase();
        h.matches(&n).count()
    }
}

/// Fast whitespace normalizer matching ModQA's `norm_text` behavior for hot paths.
#[pyfunction]
fn norm_whitespace(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    let mut first = true;
    for part in text.split_whitespace() {
        if !first {
            out.push(' ');
        }
        out.push_str(part);
        first = false;
    }
    out
}

/// Extract simple HTML/XML tags `<...>` in linear time without regex backtracking.
#[pyfunction]
fn extract_html_tags(text: &str) -> Vec<String> {
    let mut out = Vec::new();
    let bytes = text.as_bytes();
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'<' {
            let start = i;
            i += 1;
            let mut found = false;
            while i < bytes.len() {
                if bytes[i] == b'<' {
                    // Restart candidate tag on nested '<'
                    break;
                }
                if bytes[i] == b'>' {
                    if i > start + 1 {
                        out.push(text[start..=i].to_string());
                    }
                    i += 1;
                    found = true;
                    break;
                }
                i += 1;
            }
            if !found {
                continue;
            }
        } else {
            i += 1;
        }
    }
    out
}

/// Count frequency of normalized lowercase whitespace-separated tokens.
#[pyfunction]
fn count_word_tokens(text: &str) -> HashMap<String, usize> {
    let mut counts: HashMap<String, usize> = HashMap::new();
    for tok in text.split(|c: char| !c.is_alphanumeric() && c != '_' && c != '\'') {
        if tok.is_empty() {
            continue;
        }
        *counts.entry(tok.to_lowercase()).or_insert(0) += 1;
    }
    counts
}

#[pymodule]
fn _native_core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(fast_search_count, m)?)?;
    m.add_function(wrap_pyfunction!(norm_whitespace, m)?)?;
    m.add_function(wrap_pyfunction!(extract_html_tags, m)?)?;
    m.add_function(wrap_pyfunction!(count_word_tokens, m)?)?;
    Ok(())
}
