use serde::{Deserialize, Serialize};
use serde_json::Value;

pub const PROTOCOL_VERSION: &str = "1.0";

#[derive(Debug, Serialize)]
pub struct WorkerRequest {
    pub request_id: String,
    pub method: String,
    pub params: Value,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct WorkerError {
    pub code: String,
    pub message: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct WorkerResponse {
    pub ok: bool,
    pub result: Option<Value>,
    pub error: Option<WorkerError>,
}

impl WorkerResponse {
    pub fn err(code: &str, message: impl Into<String>) -> Self {
        Self {
            ok: false,
            result: None,
            error: Some(WorkerError {
                code: code.to_string(),
                message: message.into(),
            }),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn test_worker_request_serialization_utf8() {
        let req = WorkerRequest {
            request_id: "r1".to_string(),
            method: "project.inspect".to_string(),
            params: json!({ "xml_path": r"D:\Projects\ESP\skyrim\Ксельзар\mod.xml" }),
        };
        let raw = serde_json::to_string(&req).expect("serialize");
        assert!(raw.contains("Ксельзар"));
        assert!(raw.contains("\"method\":\"project.inspect\""));
    }

    #[test]
    fn test_worker_response_error_helper() {
        let err = WorkerResponse::err("conflict", "Файл изменён");
        assert!(!err.ok);
        assert!(err.result.is_none());
        let e = err.error.expect("error payload");
        assert_eq!(e.code, "conflict");
        assert_eq!(e.message, "Файл изменён");
    }

    #[test]
    fn test_worker_response_corrupted_json_rejected() {
        assert!(serde_json::from_str::<WorkerResponse>("{broken").is_err());
    }
}
