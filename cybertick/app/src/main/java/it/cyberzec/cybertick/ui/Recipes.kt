package it.cyberzec.cybertick.ui

import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.itemsIndexed
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicText
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.cybertick.voice.toolSpec
import it.cyberzec.cybertick.App
import it.cyberzec.cybertick.Cooking
import it.cyberzec.cybertick.Ingredient
import it.cyberzec.cybertick.Loaded
import it.cyberzec.cybertick.LocalShell
import it.cyberzec.cybertick.R
import it.cyberzec.cybertick.RecipeStore
import it.cyberzec.cybertick.RecipeSummary
import it.cyberzec.cybertick.dishEmoji
import it.cyberzec.cybertick.ToolRegistry
import it.cyberzec.cybertick.amount
import it.cyberzec.cybertick.attempt
import it.cyberzec.cybertick.nameFor
import it.cyberzec.cybertick.fmtMinutes
import it.cyberzec.cybertick.fold
import it.cyberzec.cybertick.matchRecipe
import it.cyberzec.cybertick.moved
import it.cyberzec.cybertick.photoWidths
import it.cyberzec.cybertick.cookingNow
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalHapticFeedback
import it.cyberzec.cybertick.stepIngredients
import it.cyberzec.cybertick.quote
import it.cyberzec.cybertick.recipeStore
import it.cyberzec.cybertick.words
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive
import kotlin.math.abs

/** Ricette, PAGES-SPEC §1: the list, and cooking mode for the open recipe. */
@Composable
fun RecipesRoute(app: App) {
    val store = remember { recipeStore(app) }
    val cooking by store.cooking.collectAsState()
    val request by store.openRequest.collectAsState()
    var opening by remember { mutableStateOf(store.resumable()) } // back to what was being cooked
    var offline by remember { mutableLongStateOf(0L) }
    var failed by remember { mutableStateOf<String?>(null) }
    var gone by remember { mutableStateOf(false) } // the failed one is not on the server any more (404)
    LaunchedEffect(request) { request?.let { opening = it; store.openRequest.value = null } }
    LaunchedEffect(opening) {
        val id = opening ?: return@LaunchedEffect
        attempt { store.recipe(id) } // a cancel (the voice's request changed the key) is not a failure: the new key opens it
            .onSuccess { offline = it.offlineSince; store.open(it.value) }
            .onFailure { android.util.Log.i("Recipes", "open: ${it.javaClass.simpleName} ${it.message}"); if (id == RecipeStore.TEMP) store.close(clear = true) else { failed = id; gone = RecipeStore.isGone(it); store.close() } } // a voice recipe lost in a kill: just the list
        opening = null
    }
    DisposableEffect(Unit) { onDispose { store.cooking.value = null } } // leaving the page; the session reopens it on return
    val c = cooking
    // the open recipe's photos to disk, and its json again while offline or while photos are still coming; again when its
    // photos change (a site's recipe fills the empty page it opened with; an import adds them)
    LaunchedEffect(c?.recipe?.id, c?.recipe?.steps?.sumOf { it.photos.size }) { c?.recipe?.id?.let { id -> store.keepFresh(id, offline, onGone = { failed = id; gone = true }) { offline = 0L } } }
    when {
        c != null -> CookingMode(app, store, c, offline)
        opening != null -> Box(Modifier.fillMaxSize()) { Skeleton(Modifier.offset(24.dp, 112.dp).size(1232.dp, 664.dp)) }
        else -> RecipeList(app, store, failed, gone, { failed = null; gone = false; opening = it })
    }
}

// ---------------------------------------------------------------- list

@Composable
private fun RecipeList(app: App, store: RecipeStore, failedId: String?, gone: Boolean, onOpen: (String?) -> Unit) {
    val shell = LocalShell.current
    var data by remember { mutableStateOf<Loaded<List<RecipeSummary>>?>(null) }
    var error by remember { mutableStateOf(false) }
    var reload by remember { mutableIntStateOf(0) }
    var search by remember { mutableStateOf<String?>(null) }
    var deleting by remember { mutableStateOf<RecipeSummary?>(null) } // a card held down
    var note by remember { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()
    LaunchedEffect(reload) {
        error = false
        runCatching { store.list() }.onSuccess { data = it }.onFailure { error = data == null }
        // the offline copy is up at once; the server's list takes its place when it answers again (usual timeouts, every 5 s)
        while ((data?.offlineSince ?: 0L) > 0) { delay(5_000); runCatching { store.list(quick = false) }.onSuccess { data = it } }
    }
    Box(Modifier.fillMaxSize()) {
        Header(stringResource(R.string.nav_recipes), { shell.go("home") }) {
            data?.offlineSince?.takeIf { it > 0 }?.let { OfflineChip(it, app.zone()) }
            // no import box: typing a URL on the Echo makes no sense; the voice and the Telegram bot do it (§12aa, §12ab)
            Column(horizontalAlignment = Alignment.End) {
                T(stringResource(R.string.recipes_ask_hint), 22, weight = 700, color = LocalColors.current.dim)
                T(stringResource(R.string.recipes_link_hint), 20, weight = 500, color = LocalColors.current.dim)
            }
            HeaderPill(stringResource(R.string.recipes_search)) { search = if (search == null) "" else null }
        }
        val top = if (search != null) 200 else 112
        search?.let { q -> TextBox(q, stringResource(R.string.recipes_search_hint), Modifier.offset(24.dp, 112.dp).width(1232.dp)) { search = it } }
        val list = data?.value?.filter { r -> search.isNullOrBlank() || fold(r.title).contains(fold(search!!.trim())) }
        val area = Modifier.offset(24.dp, top.dp).size(1232.dp, (776 - top).dp)
        when {
            failedId != null && gone -> Box(area, contentAlignment = Alignment.Center) {
                StateCard("alert", stringResource(R.string.recipes_gone), stringResource(R.string.recipes_gone_hint), action = stringResource(R.string.recipes_gone_back)) { onOpen(null) }
            }
            failedId != null -> Box(area, contentAlignment = Alignment.Center) {
                StateCard("alert", stringResource(R.string.recipes_open_failed), stringResource(R.string.recipes_error_hint), action = stringResource(R.string.retry)) { onOpen(failedId) }
            }
            error -> Box(area, contentAlignment = Alignment.Center) {
                StateCard("alert", stringResource(R.string.recipes_error), stringResource(R.string.recipes_error_hint), action = stringResource(R.string.retry)) { reload++ }
            }
            list == null -> LazyVerticalGrid(GridCells.Fixed(4), area, horizontalArrangement = Arrangement.spacedBy(16.dp), verticalArrangement = Arrangement.spacedBy(16.dp), userScrollEnabled = false) {
                items(8) { Skeleton(Modifier.height(320.dp)) }
            }
            data!!.value.isEmpty() -> Box(area, contentAlignment = Alignment.Center) {
                StateCard("fork", stringResource(R.string.recipes_empty), stringResource(R.string.recipes_empty_hint))
            }
            list.isEmpty() -> Box(area, contentAlignment = Alignment.Center) {
                StateCard("fork", stringResource(R.string.recipes_no_match), stringResource(R.string.recipes_no_match_hint))
            }
            else -> LazyVerticalGrid(GridCells.Fixed(4), area, horizontalArrangement = Arrangement.spacedBy(16.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
                itemsIndexed(list, key = { _, r -> r.id }) { i, r -> RecipeCard(store, r, Modifier.rise(i), { deleting = r }) { onOpen(r.id) } }
            }
        }
        note?.let { msg ->
            LaunchedEffect(msg) { delay(4000); note = null }
            Tile(Modifier.align(Alignment.BottomCenter).padding(24.dp).width(1232.dp).height(80.dp), alpha = 0.85f) {
                T(msg, 28, Modifier.align(Alignment.CenterStart).padding(start = 28.dp), weight = 700)
            }
        }
        deleting?.let { r ->
            CasaConfirm(stringResource(R.string.recipes_delete_title, r.title), stringResource(R.string.recipes_delete_sub), stringResource(R.string.yes),
                { deleting = null }, stringResource(R.string.no)) {
                deleting = null
                scope.launch {
                    note = try { store.delete(r.id); reload++; app.getString(R.string.recipes_deleted, r.title) } catch (e: java.io.IOException) { app.getString(R.string.recipes_net_error) }
                }
            }
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun RecipeCard(store: RecipeStore, r: RecipeSummary, modifier: Modifier, onHold: () -> Unit, onClick: () -> Unit) {
    val c = LocalColors.current
    val haptic = LocalHapticFeedback.current
    Tile(modifier.height(320.dp).clip(RoundedCornerShape(22.dp))
        .combinedClickable(remember { MutableInteractionSource() }, null, role = androidx.compose.ui.semantics.Role.Button,
            onLongClickLabel = stringResource(R.string.recipes_delete_label), onLongClick = { haptic.performHapticFeedback(HapticFeedbackType.LongPress); onHold() }, onClick = onClick),
        alpha = 0.40f, desc = r.title) {
        Column {
            RecipeImage(store, r.thumb ?: r.imageUrl, 320, Modifier.fillMaxWidth().height(200.dp), r.title)
            Column(Modifier.padding(horizontal = 18.dp, vertical = 12.dp).fillMaxHeight(), verticalArrangement = Arrangement.SpaceBetween) {
                T(r.title, 26, weight = 700, maxLines = 2)
                T(listOfNotNull(stringResource(R.string.recipes_people, r.servings), fmtMinutes(r.totalMin), "▶".takeIf { r.hasVideo }).joinToString(" · "),
                    20, weight = 700, color = c.dim, font = DmSans)
            }
        }
    }
}

@Composable
private fun RecipeImage(store: RecipeStore, path: String?, maxW: Int, modifier: Modifier, title: String) {
    // the list's 320 px thumbnail (18 KB instead of the 0.5 MB cover); the server gives the cover's own path where it has none yet
    val img by produceState<androidx.compose.ui.graphics.ImageBitmap?>(null, path) { value = path?.let { store.stepImage(it, maxW) } }
    val b = img
    // no photo (written by ChatGPT): the dish's kind drawn big on a warm ground, never a made-up photo (§12ae)
    Box(if (b != null) modifier.background(Ink.copy(alpha = 0.35f)) else modifier.background(androidx.compose.ui.graphics.Brush.linearGradient(listOf(Color(0xFF6B3A1F), Color(0xFF2A1A12)))),
        contentAlignment = Alignment.Center) {
        if (b != null) Image(b, null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
        else BasicText(dishEmoji(title), style = TextStyle(fontSize = (if (maxW > 400) 200 else 96).sp))
    }
}

// ---------------------------------------------------------------- cooking mode

@Composable
private fun CookingMode(app: App, store: RecipeStore, ck: Cooking, offlineSince: Long) {
    val shell = LocalShell.current
    val c = LocalColors.current
    val r = ck.recipe
    var full by remember { mutableStateOf(false) }
    var videoMs by remember { mutableLongStateOf(0L) }
    DisposableEffect(Unit) { shell.keepAwake(true); onDispose { shell.keepAwake(false) } }
    BackHandler { store.close() } // as "‹ Ricette": back to the list, not Home
    LaunchedEffect(full) { shell.pauseSky(full) }
    val timers by app.timers.timers.collectAsState()
    val now by produceState(System.currentTimeMillis()) { while (true) { delay(250); value = System.currentTimeMillis() } }
    val step = r.steps.getOrNull(ck.step)
    val writing by store.writing.collectAsState()
    val voice = r.id == RecipeStore.TEMP
    val more = voice && writing == "" // the model is still writing: more steps are coming
    val last = ck.step >= r.steps.size - 1 && !more
    val scope = rememberCoroutineScope()
    var saving by remember { mutableStateOf<String?>(null) } // the Salva pill's label while saving or after a failure
    var zoom by remember { mutableStateOf(false) }
    val shown by store.ingredientsShown.collectAsState()
    val used = remember(r) { stepIngredients(r) }
    DisposableEffect(Unit) { onDispose { store.ingredientsShown.value = false } }
    // never ck.copy here: the swipe's pointerInput keeps this function from an older composition (review of v26: it put back
    // 4 persone, emptied a voice recipe, brought back the voce_ copy after Salva); move() reads what is on screen now
    fun go(d: Int) = store.move(d)
    // a photo strip (the carbonara's 660x170) takes only its own height; the step's ingredients go in the room left under it
    val aspect by produceState<Float?>(null, step?.photos) { value = step?.photos?.singleOrNull()?.let { store.stepImage(it, 736) }?.let { it.width.toFloat() / it.height } }
    val stripH = aspect?.takeIf { it > 2f }?.let { (736 / it).toInt().coerceIn(120, 300) }
    val inStep = used.getOrNull(ck.step).orEmpty()
    LaunchedEffect(r, ck.step) { store.warm(r, ck.step + 1); store.warm(r, ck.step - 1) } // a swipe finds its photos decoded

    Box(Modifier.fillMaxSize()) {
        // header: ‹ Ricette, title, − 4 persone +
        Row(Modifier.offset(24.dp, 24.dp).width(1232.dp).height(72.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            Pill(stringResource(R.string.recipes_back), Modifier.height(72.dp)) { store.close() }
            Column(Modifier.weight(1f)) {
                T(r.title, 36, weight = 800, maxLines = 1)
                // a site's recipe in place of a saved one without photos (§12ak: the voice no longer says it)
                if (voice && writing == null && r.site != null && store.replaces != null) T(stringResource(R.string.recipes_replaces_note), 18, weight = 700, color = c.dim, maxLines = 1)
            }
            if (offlineSince > 0) OfflineChip(offlineSince, app.zone())
            if (voice && writing == null && r.steps.isNotEmpty()) SecondaryButton(saving ?: stringResource(R.string.recipes_save), Modifier.height(72.dp).width(if (saving == null) 150.dp else 300.dp)) {
                if (saving == null || saving == app.getString(R.string.recipes_save_failed)) {
                    saving = app.getString(R.string.recipes_saving)
                    scope.launch { saving = if (store.save().isSuccess) null else app.getString(R.string.recipes_save_failed) }
                }
            }
            SecondaryButton(stringResource(R.string.recipes_ingredients), Modifier.height(72.dp).width(210.dp)) { store.ingredientsShown.value = true }
            RoundButton("−", stringResource(R.string.recipes_fewer)) { if (ck.servings > 1) store.set(ck.copy(servings = ck.servings - 1)) }
            T(stringResource(R.string.recipes_people_long, ck.servings), 28, Modifier.width(150.dp), weight = 800, align = androidx.compose.ui.text.style.TextAlign.Center)
            RoundButton("+", stringResource(R.string.recipes_more)) { if (ck.servings < RecipeStore.MAX_SERVINGS) store.set(ck.copy(servings = ck.servings + 1)) }
        }
        // media: the step's photos, else the cover; a recipe with neither (asked by voice) shows its ingredients there instead
        val pictured = step?.photos.orEmpty().isNotEmpty() || r.image != null || r.video != null
        if (!pictured) Tile(Modifier.offset(24.dp, 112.dp).size(736.dp, 568.dp), alpha = 0.40f) {
            IngredientGrid(r, ck.servings, 2, 28, Modifier.fillMaxSize().padding(28.dp))
        } else Box(Modifier.offset(24.dp, 112.dp).size(736.dp, (stripH ?: 568).dp).clip(RoundedCornerShape(22.dp))
            .clickable(remember { MutableInteractionSource() }, null, enabled = r.video != null || step?.photos.orEmpty().isNotEmpty()) { if (step?.photos.orEmpty().isNotEmpty()) zoom = true else full = true }) {
            val photo = step?.photos?.takeIf { it.isNotEmpty() }
            if (photo != null) StepPhotos(store, photo, Modifier.fillMaxSize())
            else if (r.image?.startsWith("/") == true) StepImage(store, r.image, Modifier.fillMaxSize()) // a site's recipe not saved yet: a served path (§12ae)
            else RecipeImage(store, r.id.takeIf { r.image != null }, 736, Modifier.fillMaxSize(), r.title)
            if (r.video != null && photo == null) Box(Modifier.align(Alignment.Center).size(96.dp).clip(CircleShape).background(c.accent), contentAlignment = Alignment.Center) {
                T("▶", 40, Modifier.padding(start = 6.dp), weight = 800, color = Ink)
            }
        }
        if (pictured && stripH != null) Tile(Modifier.offset(24.dp, (128 + stripH).dp).size(736.dp, (552 - stripH).dp), alpha = 0.40f) {
            Column(Modifier.fillMaxSize().padding(28.dp).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                if (inStep.isEmpty()) IngredientGrid(r, ck.servings, 2, 28, Modifier.fillMaxWidth())
                else {
                    T(stringResource(R.string.recipes_in_step), 20, weight = 800, color = c.accent, spacing = 0.08f)
                    inStep.forEach { IngredientLine(r.ingredients[it], r.servings, ck.servings, 32) }
                }
            }
        }
        // the step
        Tile(Modifier.offset(776.dp, 112.dp).size(480.dp, 568.dp).pointerInput(ck.step) {
            var dx = 0f
            detectHorizontalDragGestures(onDragStart = { dx = 0f }, onDragEnd = { if (abs(dx) > 80) go(if (dx < 0) 1 else -1) }) { _, d -> dx += d }
        }, alpha = 0.40f) {
            Column(Modifier.fillMaxSize().padding(28.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    T(if (r.steps.isEmpty()) stringResource(R.string.recipes_step_first) else stringResource(R.string.recipes_step_of, ck.step + 1, r.steps.size), 20, Modifier.weight(1f), weight = 800, color = c.accent, spacing = 0.08f)
                    if (r.steps.size in 2..16) Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        r.steps.indices.forEach { i -> Box(Modifier.size(10.dp).clip(CircleShape).background(if (i == ck.step) c.accent else Color.White.copy(alpha = if (i < ck.step) 0.55f else 0.22f))) }
                    }
                }
                val slide = with(LocalDensity.current) { 24.dp.roundToPx() }
                AnimatedContent(ck.step, Modifier.weight(1f), label = "step", transitionSpec = {
                    val dir = if (targetState > initialState) 1 else -1
                    (fadeIn(tween(220)) + slideInHorizontally(tween(220)) { dir * slide }) togetherWith (fadeOut(tween(220)) + slideOutHorizontally(tween(220)) { -dir * slide })
                }) { i ->
                    val text = r.steps.getOrNull(i)?.text ?: when {
                        more -> stringResource(R.string.recipes_writing) // the page opened before the first step was written
                        voice && !writing.isNullOrEmpty() -> writing!!
                        else -> stringResource(R.string.recipes_no_steps)
                    }
                    val sc = rememberScrollState()
                    Box(Modifier.fillMaxSize()) {
                    Column(Modifier.fillMaxSize().verticalScroll(sc), verticalArrangement = Arrangement.spacedBy(18.dp)) {
                        // what this step uses, already scaled, first (as a cook sets it out): a long step's text scrolls, these stay in sight
                        used.getOrNull(i)?.takeIf { it.isNotEmpty() && stripH == null }?.let { ids ->
                            Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(c.accent.copy(alpha = 0.10f)).padding(horizontal = 18.dp, vertical = 12.dp)) {
                                T(stringResource(R.string.recipes_in_step), 18, weight = 800, color = c.accent, spacing = 0.08f)
                                ids.forEach { IngredientLine(r.ingredients[it], r.servings, ck.servings, 28) }
                            }
                        }
                        T(text, if (text.length > 160) 28 else 34, weight = 600, maxLines = 40, color = if (r.steps.getOrNull(i) == null && more) c.dim else c.text)
                    }
                    // more text below: say so, instead of a line cut in half at the card's edge
                    if (sc.canScrollForward) Box(Modifier.align(Alignment.BottomCenter).fillMaxWidth().height(80.dp)
                        .background(androidx.compose.ui.graphics.Brush.verticalGradient(listOf(Color.Transparent, Ink.copy(alpha = 0.92f))))) {
                        T(stringResource(R.string.recipes_more_text), 20, Modifier.align(Alignment.BottomCenter).padding(bottom = 4.dp), weight = 800, color = c.accent)
                    }
                    }
                }
                if (voice && r.steps.isNotEmpty() && !writing.isNullOrEmpty()) T(writing!!, 22, weight = 700, color = Orange, maxLines = 2) // cut: incomplete, no Salva
                if (voice && !writing.isNullOrEmpty()) PrimaryButton(stringResource(R.string.retry)) { store.retry() }
                step?.timerS?.let { s ->
                    PrimaryButton(stringResource(R.string.recipes_start_timer, if (s < 60) "$s s" else fmtMinutes((s + 59) / 60).orEmpty())) { startStepTimer(app, ck) }
                }
                if (r.video != null && step?.videoAtS != null) SecondaryButton(stringResource(R.string.recipes_watch_step), Modifier.fillMaxWidth().height(72.dp)) {
                    videoMs = step.videoAtS * 1000L; full = true
                }
            }
        }
        // bottom bar: ‹ Indietro · the soonest timer · Avanti ›
        Row(Modifier.offset(24.dp, 696.dp).width(1232.dp).height(80.dp), horizontalArrangement = Arrangement.spacedBy(16.dp), verticalAlignment = Alignment.CenterVertically) {
            Tile(Modifier.width(360.dp).fillMaxHeight(), alpha = 0.45f, onClick = { go(-1) }) {
                T(stringResource(R.string.recipes_prev), 28, Modifier.align(Alignment.Center), weight = 800, color = if (ck.step == 0) c.faint.copy(alpha = 0.4f) else c.text)
            }
            Tile(Modifier.weight(1f).fillMaxHeight(), alpha = 0.40f, onClick = { shell.go("timer") }) {
                val t = timers.firstOrNull()
                Row(Modifier.align(Alignment.Center).padH(20), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                    Icon("timer", 36.dp, c.accent)
                    if (t == null) T(stringResource(R.string.no_timer_active), 24, weight = 600, color = c.dim)
                    else {
                        T(fmtTimer(t.leftMs(now)), 40, weight = 700, font = DmSans, tight = true)
                        T(t.label, 20, Modifier.weight(1f, fill = false), weight = 600, color = c.dim)
                    }
                }
            }
            Box(Modifier.width(360.dp).fillMaxHeight().clip(RoundedCornerShape(22.dp)).background(c.accent)
                .clickable(remember { MutableInteractionSource() }, null, role = androidx.compose.ui.semantics.Role.Button) { if (last) store.close(clear = true) else go(1) }, contentAlignment = Alignment.Center) {
                T(stringResource(if (last) R.string.recipes_done else R.string.recipes_next), 28, weight = 800, color = Ink)
            }
        }
        if (shown) {
            BackHandler { store.ingredientsShown.value = false }
            Box(Modifier.fillMaxSize().background(Color.Black.copy(alpha = 0.55f)).clickable(remember { MutableInteractionSource() }, null) { store.ingredientsShown.value = false }) {
                Tile(Modifier.offset(24.dp, 24.dp).size(1232.dp, 752.dp).clickable(remember { MutableInteractionSource() }, null) {}, alpha = 0.94f) {
                    Column(Modifier.fillMaxSize().padding(horizontal = 36.dp, vertical = 24.dp), verticalArrangement = Arrangement.spacedBy(20.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            T(stringResource(R.string.recipes_ingredients_for, ck.servings), 36, Modifier.weight(1f), weight = 800)
                            Pill(stringResource(R.string.close), Modifier.height(72.dp)) { store.ingredientsShown.value = false }
                        }
                        val n = r.ingredients.size // measured on the Echo: 12 lines at 32 px left half the box empty
                        IngredientGrid(r, ck.servings, if (n > 20) 3 else 2, if (n > 20) 28 else if (n > 16) 32 else 36, Modifier.weight(1f).fillMaxWidth())
                    }
                }
            }
        }
        if (zoom && step?.photos.orEmpty().isNotEmpty()) {
            BackHandler { zoom = false }
            Box(Modifier.fillMaxSize().background(Color.Black).clickable(remember { MutableInteractionSource() }, null) { zoom = false }) {
                Row(Modifier.fillMaxSize().padding(horizontal = 24.dp, vertical = 120.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    step!!.photos.forEach { StepImage(store, it, Modifier.weight(1f).fillMaxHeight(), fit = true, maxW = 1280) }
                }
                Pill(stringResource(R.string.close), Modifier.align(Alignment.TopEnd).padding(24.dp).height(72.dp)) { zoom = false }
            }
        }
        if (full && r.video != null) {
            BackHandler { full = false }
            Box(Modifier.fillMaxSize().background(Color.Black)) {
                RecipePlayer(app, r.video, videoMs, Modifier.fillMaxSize()) { videoMs = it }
                Pill(stringResource(R.string.close), Modifier.align(Alignment.TopEnd).padding(24.dp).height(72.dp)) { full = false }
            }
        }
    }
}

/** A step's 1-4 photos in the media box: one fills it, two side by side, three or four as one big and the rest stacked beside it. */
@Composable
private fun StepPhotos(store: RecipeStore, paths: List<String>, modifier: Modifier) {
    val gap = Modifier.padding(2.dp)
    when (paths.size) {
        1 -> StepImage(store, paths[0], modifier)
        2 -> Row(modifier) { paths.forEach { StepImage(store, it, gap.weight(1f).fillMaxHeight(), maxW = photoWidths(2)[0]) } }
        else -> Row(modifier) {
            val w = photoWidths(paths.size) // the sizes RecipeStore.warm decodes ahead
            StepImage(store, paths[0], gap.weight(3f).fillMaxHeight(), maxW = w[0])
            Column(Modifier.weight(2f).fillMaxHeight()) { paths.drop(1).forEach { StepImage(store, it, gap.weight(1f).fillMaxWidth(), maxW = w[1]) } }
        }
    }
}

/**
 * A step's photo. A wide strip (the carbonara's 660x170) is shown whole across the box, a usual photo fills it;
 * while it loads or if it cannot, the fork on the same dark ground as a missing cover.
 */
@Composable
private fun StepImage(store: RecipeStore, path: String, modifier: Modifier, fit: Boolean = false, maxW: Int = 736) {
    // already decoded (prefetched): in the first frame, never the fork for a moment
    val img = remember(path, maxW) { mutableStateOf(store.cachedImage(path, maxW)) }
    LaunchedEffect(path, maxW) {
        if (img.value == null) repeat(4) { store.stepImage(path, maxW)?.let { img.value = it; return@LaunchedEffect }; delay(2_000) } // a site's photo may still be on its way (§12ae)
    }
    Box(modifier.clip(RoundedCornerShape(6.dp)).background(Ink.copy(alpha = 0.35f)), contentAlignment = Alignment.Center) {
        val b = img.value
        if (b != null) Image(b, null, Modifier.fillMaxSize(), contentScale = if (fit || b.width > 2 * b.height) ContentScale.Fit else ContentScale.Crop)
        else Icon("fork", 64.dp, LocalColors.current.faint, stroke = 1.5f)
    }
}

@Composable
private fun RoundButton(s: String, desc: String, onClick: () -> Unit) =
    Tile(Modifier.size(72.dp), alpha = 0.45f, radius = 36, onClick = onClick, desc = desc) { T(s, 36, Modifier.align(Alignment.Center), weight = 700) }

/** All the ingredients, scaled, in [cols] columns filled top to bottom; scrolls only past what fits (a 15-item recipe does not). */
@Composable
private fun IngredientGrid(r: it.cyberzec.cybertick.Recipe, servings: Int, cols: Int, size: Int, modifier: Modifier) {
    val rows = (r.ingredients.size + cols - 1) / cols
    Row(modifier.verticalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(36.dp)) {
        (0 until cols).forEach { col ->
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                r.ingredients.drop(col * rows).take(rows).forEach { IngredientLine(it, r.servings, servings, size) }
            }
        }
    }
}

@Composable
private fun IngredientLine(ing: Ingredient, base: Int, servings: Int, size: Int = 24) {
    val c = LocalColors.current
    val amount = ing.amount(base, servings)
    val text = if (amount == null) buildAnnotatedString { append(ing.text) } else buildAnnotatedString {
        withStyle(SpanStyle(color = c.accent, fontWeight = FontWeight(800))) { append(amount) }
        append(" " + ing.nameFor(base, servings))
    }
    BasicText(text, Modifier.padding(vertical = 2.dp), style = TextStyle(color = c.text, fontSize = size.sp, lineHeight = (size * 1.3).sp, fontFamily = Manrope, fontWeight = FontWeight(600)))
}

/** The current step's timer: "<titolo> · passo N" (the title is cut, not the step number). */
private fun startStepTimer(app: App, ck: Cooking): String? {
    val s = ck.recipe.steps.getOrNull(ck.step)?.timerS ?: return null
    val suffix = " · passo ${ck.step + 1}"
    val label = ck.recipe.title.take(40 - suffix.length).trimEnd() + suffix
    app.timers.start(s * 1000L, label)
    return "started a ${words(s.toLong())} timer labeled ${quote(label)}"
}

// ---------------------------------------------------------------- voice

/** Ricette's voice tools: recipe_step and open_recipe (PAGES-SPEC §1). */
fun registerRecipesTools(app: App, r: ToolRegistry) {
    fun enumProp(vararg v: String) = JsonObject(mapOf("type" to JsonPrimitive("string"), "enum" to JsonArray(v.map(::JsonPrimitive))))
    r.register(toolSpec(
        "recipe_step", "In cooking mode (a recipe open on the screen): go to the next or previous step, repeat the current one, start its timer, or show all the ingredients.",
        mapOf("action" to enumProp("next", "previous", "repeat", "start_timer", "ingredients")), "action",
    ), offered = ::cookingNow) { a ->
        val store = recipeStore(app)
        val ck = store.cooking.value ?: return@register "error: no recipe is open"
        val n = ck.recipe.steps.size
        val action = a["action"]?.jsonPrimitive?.contentOrNull
        if (n == 0 && action in setOf("next", "previous", "repeat")) return@register "the recipe is still being written: no steps yet"
        val next = when (action) {
            "next" -> ck.moved(1)
            "previous" -> ck.moved(-1)
            "repeat" -> ck
            "start_timer" -> return@register startStepTimer(app, ck) ?: "error: step ${ck.step + 1} of $n has no timer"
            "ingredients" -> {
                store.ingredientsShown.value = true
                return@register "showing the ingredients for ${ck.servings}: " + ck.recipe.ingredients.joinToString("; ") { i -> i.amount(ck.recipe.servings, ck.servings)?.let { "$it ${i.nameFor(ck.recipe.servings, ck.servings)}" } ?: i.text }
            }
            else -> throw IllegalArgumentException("action is next, previous, repeat, start_timer or ingredients")
        }
        store.set(next)
        "step ${next.step + 1} of $n: ${ck.recipe.steps.getOrNull(next.step)?.text.orEmpty()}"
    }
    r.register(toolSpec(
        "show_recipe", "Show the recipe for a dish on the screen in cooking mode, at once: a saved one if it matches, otherwise a new one written for 4 people. Use it whenever the user asks how to make or cook a dish or for its recipe.",
        mapOf("name" to JsonObject(mapOf("type" to JsonPrimitive("string"), "description" to JsonPrimitive("The dish, as said, e.g. ragù")))), "name",
    )) { a ->
        val name = a["name"]?.jsonPrimitive?.contentOrNull.orEmpty().trim().take(80)
        require(name.isNotEmpty()) { "name is the dish" }
        val store = recipeStore(app)
        // shortcut: only the cached list (no network wait before the page opens); a recipe saved elsewhere seconds ago is missed
        val saved = runCatching { store.cachedList() }.getOrNull()?.let { matchRecipe(it, name) }
        // §12ae: one saved without a picture (written by ChatGPT) does not win over the site's version with its photos
        if (saved != null && saved.imageUrl != null) {
            store.openRequest.value = saved.id
            Nav.go("ricette")
            return@register "showing the saved recipe ${saved.title}"
        }
        store.ask(name, replaces = saved?.id)
        Nav.go("ricette")
        // no wait for the search: the bridge speaks with the call (§12ak), the page fills as the site answers
        "showing a new recipe for $name"
    }
    r.register(toolSpec(
        "open_recipe", "Open one of the saved recipes on the screen, in cooking mode.",
        mapOf("name" to JsonObject(mapOf("type" to JsonPrimitive("string"), "description" to JsonPrimitive("The recipe's name, e.g. carbonara")))), "name",
    )) { a ->
        val name = a["name"]?.jsonPrimitive?.contentOrNull.orEmpty()
        val store = recipeStore(app)
        val hit = matchRecipe(store.list().value, name) ?: return@register "error: no saved recipe matches ${quote(name)}"
        store.openRequest.value = hit.id
        Nav.go("ricette")
        "showing ${hit.title}"
    }
}
