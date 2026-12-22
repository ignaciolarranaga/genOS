package org.genos.shell

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp

/**
 * Minimal Compose host shell (GO-003 spike).
 *
 * It renders a static placeholder only: no LLM, no Rust core, no app templates.
 * The generic renderer arrives with GO-017 and the FFI bridge with GO-016.
 */
class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            MaterialTheme {
                Surface(modifier = Modifier.fillMaxSize()) {
                    ShellPlaceholder(ShellStatus.current())
                }
            }
        }
    }
}

/** Static, platform-independent description of what the spike shell shows. */
data class ShellStatus(val title: String, val subtitle: String) {
    companion object {
        const val TITLE = "genOS"
        const val SUBTITLE = "Host shell spike — no core or model connected"

        fun current(): ShellStatus = ShellStatus(TITLE, SUBTITLE)
    }
}

@Composable
fun ShellPlaceholder(status: ShellStatus, modifier: Modifier = Modifier) {
    Column(
        modifier = modifier.fillMaxSize().padding(24.dp),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Text(
            text = status.title,
            style = MaterialTheme.typography.headlineLarge,
            modifier = Modifier.testTag("shell-title"),
        )
        Text(
            text = status.subtitle,
            style = MaterialTheme.typography.bodyMedium,
            modifier = Modifier.testTag("shell-subtitle"),
        )
    }
}

@Preview(showBackground = true)
@Composable
private fun ShellPlaceholderPreview() {
    MaterialTheme { ShellPlaceholder(ShellStatus.current()) }
}
