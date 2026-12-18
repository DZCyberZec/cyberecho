package it.cyberzec.cybertick

import androidx.compose.runtime.mutableStateListOf
import it.cyberzec.cybertick.ui.ApplianceEvent
import it.cyberzec.cybertick.ui.applianceEventsOf
import kotlinx.serialization.json.JsonObject

/** What the appliance alerts remember across restarts: the event ids already spoken and the finished cycles whose tile was tapped away. */
class ApplianceStore(private val load: (String) -> String?, private val save: (String, String) -> Unit) {
    private fun read(k: String) = load(k)?.split('\n')?.filter { it.isNotEmpty() }.orEmpty()
    private val said = read("said").toMutableList()
    /** Observed by Home: a tap hides the finished machine at once. */
    val dismissed = mutableStateListOf<String>().also { it += read("dismissed") }

    fun isSaid(id: String) = id in said

    fun markSaid(id: String) {
        said += id
        while (said.size > 100) said.removeAt(0) // the server keeps events 30 minutes: 100 ids are days
        save("said", said.joinToString("\n"))
    }

    fun dismiss(key: String) {
        dismissed += key
        while (dismissed.size > 20) dismissed.removeAt(0)
        save("dismissed", dismissed.joinToString("\n"))
    }
}

/** The first event to say: the server wants it spoken, and it was not spoken before. */
internal fun nextToSay(events: List<ApplianceEvent>, said: (String) -> Boolean) = events.firstOrNull { it.speak && it.speech.isNotBlank() && !said(it.id) }

/**
 * Says `appliance_events[].speech` once per id (HANDOFF §12at), from the state the app already polls. [ready] is false while a voice turn,
 * a ringing timer or alarm, or a dictation is going on: the event waits (the server keeps it speakable for 15 minutes) and is never cut in.
 * The id is stored before [say], so a crash or restart in the middle never repeats it.
 */
class ApplianceVoice(private val store: ApplianceStore, private val state: () -> JsonObject?, private val ready: () -> Boolean, private val say: (String) -> Unit) {
    /** True when it started saying something. */
    fun step(): Boolean {
        val e = nextToSay(applianceEventsOf(state()), store::isSaid) ?: return false
        if (!ready()) return false
        store.markSaid(e.id)
        say(e.speech)
        return true
    }
}
