use std::collections::HashMap;
use std::path::Path;

/// Read OMP session recaps, keeping the newest `created_at` per session id.
/// Any failure yields an empty map: recaps are optional display text.
pub fn load(home: &Path) -> HashMap<String, String> {
    let path = home.join(".omp/agent/history.db");
    load_at(&path).unwrap_or_default()
}

fn load_at(path: &Path) -> anyhow::Result<HashMap<String, String>> {
    let conn = crate::db::open_readonly(path)?;
    conn.busy_timeout(std::time::Duration::from_millis(200))?;
    let mut stmt = conn.prepare(
        "SELECT session_id, recap FROM session_recaps \
         WHERE session_id IS NOT NULL AND recap IS NOT NULL \
         ORDER BY created_at ASC, id ASC",
    )?;
    let mut out = HashMap::new();
    let mut rows = stmt.query([])?;
    while let Some(row) = rows.next()? {
        let session_id: String = row.get(0)?;
        let recap: String = row.get(1)?;
        out.insert(session_id, recap);
    }
    Ok(out)
}
