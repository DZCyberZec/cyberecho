package it.cyberzec.cybertick.ui

import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
import it.cyberzec.cybertick.App
import it.cyberzec.cybertick.LocalShell
import it.cyberzec.cybertick.R
import it.cyberzec.cybertick.ToolRegistry

/** Radio, PAGES-SPEC §7 (WP C). Stub until the work package lands. */
@Composable
fun RadioRoute(@Suppress("UNUSED_PARAMETER") app: App) {
    val shell = LocalShell.current
    Placeholder(stringResource(R.string.nav_radio), "radio") { shell.go("home") }
}

/** Radio's voice tools, registered once at start (see ToolRegistry). */
@Suppress("UNUSED_PARAMETER")
fun registerRadioTools(app: App, r: ToolRegistry) {}
