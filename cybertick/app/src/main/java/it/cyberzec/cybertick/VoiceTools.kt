package it.cyberzec.cybertick

import it.cyberzec.cybertick.ui.registerCamerasTools
import it.cyberzec.cybertick.ui.registerRadioTools
import it.cyberzec.cybertick.ui.registerRecipesTools
import it.cyberzec.cybertick.ui.registerScenesTools
import it.cyberzec.cybertick.ui.registerShoppingTools
import it.cyberzec.cybertick.ui.registerTimersPageTools
import it.cyberzec.cybertick.ui.registerWeatherTools
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/**
 * Voice tools the feature pages add next to [AppTools]' built-ins. Where TECHO5 has the tool, copy its name,
 * arguments and English result text exactly (echod/internal/feature/assistant/tools.go): ehigpt-bridge's fast
 * path and replies then work unchanged. Build [spec] with `com.cybertick.voice.toolSpec`.
 */
class ToolRegistry {
    private class Tool(val spec: JsonObject, val run: suspend (JsonObject) -> String, val offered: () -> Boolean)
    @Volatile private var tools: Map<String, Tool> = emptyMap() // copy-on-write: registered on main, read by the voice thread

    /**
     * [run] gets the model's parsed arguments on the main thread; throwing reports `error: <message>` to the model. [offered]:
     * whether the tool is in this turn's list at all (recipe_step only with a recipe open: else "avanti" is not a cooking step).
     */
    @Synchronized
    fun register(spec: JsonObject, offered: () -> Boolean = { true }, run: suspend (args: JsonObject) -> String) {
        val name = spec["function"]?.jsonObject?.get("name")?.jsonPrimitive?.contentOrNull
        require(!name.isNullOrBlank()) { "tool spec without function.name" }
        require(name !in AppTools.BUILT_IN && name !in tools) { "voice tool $name is already registered" }
        tools = tools + (name to Tool(spec, run, offered))
    }

    /** In registration order, sent after the built-ins. */
    val specs: List<JsonObject> get() = tools.values.filter { it.offered() }.map { it.spec }

    /** The tool's result, or null when no page registered [name]. */
    suspend fun run(name: String, args: JsonObject): String? = tools[name]?.run?.invoke(args)
}

/** Called once from App.onCreate. Each work package fills the hook in its own page file. */
fun registerFeatureTools(app: App, r: ToolRegistry) {
    registerRecipesTools(app, r)
    registerTimersPageTools(app, r)
    registerShoppingTools(app, r)
    registerScenesTools(app, r)
    registerCamerasTools(app, r)
    registerWeatherTools(app, r)
    registerRadioTools(app, r)
}
