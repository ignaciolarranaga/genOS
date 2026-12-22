//! AppSpec contract crate for genOS.
//!
//! Bootstrap only (GO-001): this crate exposes the supported schema version so
//! the workspace, toolchain and CI can be exercised. Parsing, limits and typed
//! structures arrive with GO-010; see `docs/APP_SPEC.md` and
//! `schemas/appspec-v0.schema.json` (GO-002) for the contract.
//!
//! The crate is portable: no platform, I/O or network dependencies.

/// The only AppSpec `schemaVersion` this build accepts.
pub const SUPPORTED_SCHEMA_VERSION: u32 = 0;

/// Error returned when a candidate declares a schema version this build does not support.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct UnsupportedSchemaVersion {
    /// The version found in the candidate.
    pub found: u64,
}

impl core::fmt::Display for UnsupportedSchemaVersion {
    fn fmt(&self, f: &mut core::fmt::Formatter<'_>) -> core::fmt::Result {
        write!(
            f,
            "unsupported AppSpec schemaVersion {} (supported: {})",
            self.found, SUPPORTED_SCHEMA_VERSION
        )
    }
}

impl std::error::Error for UnsupportedSchemaVersion {}

/// Checks a declared `schemaVersion`, failing closed on anything but the supported version.
///
/// # Errors
///
/// Returns [`UnsupportedSchemaVersion`] for every value other than
/// [`SUPPORTED_SCHEMA_VERSION`], including future versions.
pub fn check_schema_version(found: u64) -> Result<(), UnsupportedSchemaVersion> {
    if found == u64::from(SUPPORTED_SCHEMA_VERSION) {
        Ok(())
    } else {
        Err(UnsupportedSchemaVersion { found })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn accepts_supported_version() {
        assert_eq!(check_schema_version(0), Ok(()));
    }

    #[test]
    fn rejects_future_version() {
        assert_eq!(
            check_schema_version(1),
            Err(UnsupportedSchemaVersion { found: 1 })
        );
    }

    #[test]
    fn rejects_extreme_version() {
        assert_eq!(
            check_schema_version(u64::MAX),
            Err(UnsupportedSchemaVersion { found: u64::MAX })
        );
    }

    #[test]
    fn error_message_is_deterministic() {
        let err = UnsupportedSchemaVersion { found: 7 };
        assert_eq!(
            err.to_string(),
            "unsupported AppSpec schemaVersion 7 (supported: 0)"
        );
    }
}
