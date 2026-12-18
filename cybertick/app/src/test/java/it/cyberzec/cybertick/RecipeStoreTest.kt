package it.cyberzec.cybertick

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Test
import java.io.IOException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.yield

class RecipeStoreTest {
    @Test fun scalingAndFormat() {
        assertEquals("750 g", Ingredient("500 g macinato", 500.0, "g", "macinato").amount(4, 6)) // acceptance 3
        assertNull(Ingredient("Sale q.b.").amount(4, 6)) // q.b. stays as it is
        assertEquals("1½", Ingredient("1 cipolla", 1.0, "", "cipolla").amount(4, 6))
        assertEquals("¼", Ingredient("1 cipolla", 1.0, "", "cipolla").amount(4, 1)) // never rounds to nothing
        assertEquals("1½ cucchiai", Ingredient("3 cucchiai olio", 3.0, "cucchiai", "olio").amount(4, 2))
        assertEquals("0,5 g", Ingredient("2 g lievito", 2.0, "g", "lievito").amount(4, 1)) // small weights keep their proportion, no 1 g floor
        assertEquals("1½", Ingredient("1.5 cipolle", 1.5, "", "cipolle").amount(4, 4)) // as written when nothing changes
        assertEquals("2", fmtQty(1.99))
    }

    /** Dosi (Fase 2): the real tiramisù (GialloZafferano, for 10) and pasta alla norma (for 6), as the server sends them. */
    @Test fun scaledAmountsAreCleanAndCountedThingsWhole() {
        fun load(id: String) = json.decodeFromString<Recipe>(javaClass.getResource("/recipes/$id.json")!!.readText())
        fun amounts(r: Recipe, n: Int) = r.ingredients.mapNotNull { it.amount(r.servings, n) }
        val t = load("tiramisu-web")
        assertEquals(10, t.servings)
        assertEquals(listOf("1 kg", "8", "350 g", "200 g", "200 g"), amounts(t, 10))
        assertEquals(listOf("400 g", "3", "140 g", "80 g", "80 g"), amounts(t, 4)) // 3.2 uova: 3, never 3¼
        assertEquals(listOf("500 g", "4", "180 g", "100 g", "100 g"), amounts(t, 5))
        assertEquals(listOf("700 g", "6", "250 g", "140 g", "140 g"), amounts(t, 7)) // 5.6 uova: 6
        val n = load("norma-web")
        assertEquals(6, n.servings)
        assertEquals(listOf("500 g", "1", "150 g", "1½ kg", "4 spicchi"), amounts(n, 6))
        assertEquals(listOf("330 g", "⅔", "100 g", "1 kg", "3 spicchi"), amounts(n, 4)) // ⅔ melanzana (nearest of ¼ ⅓ ½ ⅔ ¾); 2.7 spicchi: 3
        assertEquals(listOf("420 g", "¾", "130 g", "1¼ kg", "3 spicchi"), amounts(n, 5))
        assertEquals(listOf("250 g", "½", "75 g", "750 g", "2 spicchi"), amounts(n, 3)) // under a kilo: grams
        assertEquals(listOf("1000 g", "2", "300 g", "3 kg", "8 spicchi"), amounts(n, 12))
        val egg = Ingredient("Tuorli (di uova medie) 6", 6.0, "", "Tuorli (di uova medie)")
        assertEquals(listOf("2", "8", "11"), listOf(1, 5, 7).map { egg.amount(4, it) }) // 1.5 tuorli: 2
    }

    @Test fun asWrittenWhenTheServingsDoNotChange() {
        fun a(q: Double, u: String, n: String, base: Int = 4, to: Int = 4) = Ingredient("$q $u $n", q, u, n).amount(base, to)
        assertEquals("0,1 kg", a(0.1, "kg", "zucchero")) // fmtQty made it "0 kg"
        assertEquals("0,4 l", a(0.4, "l", "latte")) // ... and "½ l"
        assertEquals("⅓ tazza", a(0.333, "tazza", "zucchero")) // ... and "¼"
        assertEquals("1,2 kg", a(1.2, "kg", "patate"))
        assertEquals("1¼ l", a(1.25, "l", "brodo"))
        assertEquals("100", plainQty(100.0))
    }

    @Test fun scalingRoundsToUsefulUnitsAndFractions() {
        fun a(q: Double, u: String, n: String, base: Int, to: Int) = Ingredient("$q $u $n", q, u, n).amount(base, to)
        assertEquals("100 g", a(0.4, "kg", "zucchero", 4, 1)) // kg under a kilo become grams
        assertEquals("200 g", a(0.1, "kg", "zucchero", 4, 8))
        assertEquals("200 ml", a(0.4, "l", "latte", 4, 2))
        assertEquals("1 kg", a(0.5, "kg", "farina", 4, 8))
        assertEquals("⅔ tazza", a(1 / 3.0, "tazza", "zucchero", 4, 8)) // ⅓ -> ⅔, not ½
        assertEquals("1⅓ tazze", a(1 / 3.0, "tazza", "zucchero", 4, 16))
        assertEquals("¾", a(1.0, "", "cipolla", 4, 3))
        assertEquals("0,25 g", a(2.0, "g", "lievito", 8, 1)) // the old 1 g floor made it 4 times too much
        assertEquals("1 g", a(2.0, "g", "lievito", 8, 4))
        assertEquals("0,5 ml", a(2.0, "ml", "aroma", 8, 2))
    }

    @Test fun vagueAndCountedUnitsKeepTheirPlural() {
        val pinch = Ingredient("1 pizzico di sale", 1.0, "pizzico", "sale")
        assertEquals("1 pizzico", pinch.amount(4, 8)) // never "2 pizzico": a pinch stays a pinch
        assertEquals("1 pizzico", pinch.amount(8, 1))
        assertEquals("2 pizzichi", Ingredient("2 pizzichi di sale", 2.0, "pizzichi", "sale").amount(4, 8))
        val named = Ingredient("1 pizzico di sale", 1.0, "", "pizzico di sale")
        assertEquals("1", named.amount(4, 8)) // the word is in the name: not doubled either
        assertNull(Ingredient("Sale q.b.").amount(4, 8))
        val leaf = Ingredient("1 foglia di alloro", 1.0, "foglia", "alloro")
        assertEquals("4 foglie", leaf.amount(2, 8))
        assertEquals("1 foglia", leaf.amount(8, 2))
        val spoon = Ingredient("1 cucchiaio olio", 1.0, "cucchiaio", "olio")
        assertEquals("2 cucchiai", spoon.amount(4, 8))
        assertEquals("½ cucchiaio", spoon.amount(4, 2))
        assertEquals("1½ cucchiai", spoon.amount(4, 6))
        val eggs = Ingredient("2 uova", 2.0, "", "Uova")
        assertEquals("1 / Uovo", eggs.amount(4, 2) + " / " + eggs.nameFor(4, 2))
        assertEquals("4 / Uova", eggs.amount(4, 8) + " / " + eggs.nameFor(4, 8))
        assertEquals("Uova", eggs.nameFor(4, 4))
        assertEquals("foglie di alloro", Ingredient("1 foglia di alloro", 1.0, "", "foglia di alloro").nameFor(2, 8))
        assertEquals("uovo medio", Ingredient("1 uovo medio", 1.0, "", "uovo medio").nameFor(2, 8)) // an adjective would not agree: untouched
    }

    @Test fun aMissingRecipeIsAnHttp404AndCoversAreNamedByTheirHash() {
        assertEquals(listOf(true, false, false), listOf(IOException("HTTP 404 /api/v1/recipes/x"), IOException("HTTP 500 /x"), IllegalStateException("HTTP 404")).map(RecipeStore::isGone))
        assertEquals("/api/v1/recipes/media/ragu.ab12cd34.webp", RecipeStore.coverPathOf("ragu", "ragu.ab12cd34.webp"))
        assertEquals("/api/v1/recipes/media/ragu.ab12cd34.webp", RecipeStore.coverPathOf("ragu", "/api/v1/recipes/media/ragu.ab12cd34.webp"))
        assertEquals("/api/v1/recipes/ragu/image", RecipeStore.coverPathOf("ragu", "ragu.jpg")) // no hash: the id's cover
        assertEquals(100, RecipeStore.MAX_SERVINGS) // the server's cap (recipes.first_int)
    }

    @Test fun cacheFilesBelongToTheirRecipe() {
        assertEquals(listOf("ragu", "ragu", "ragu", "ragu-alla", "ragu", "web-5415302c9e22", "list", "voce"),
            listOf("ragu.json", "ragu.img", "step-ragu.s1.1.webp", "step-ragu-alla.s1.1.ab12cd34.webp", "step-ragu_image",
                "step-web-5415302c9e22.s1.1.webp", "list.json", "voce_.json").map(RecipeStore::owner))
        assertEquals(listOf(emptyList(), listOf(736), listOf(368, 368), listOf(440, 296, 296)), (0..3).map(::photoWidths)) // 0: a step with no photo (voice recipes) crashed warm()
    }

    @Test fun minutesAndMatching() {
        assertEquals(listOf("2 h 30", "45 min", "1 h", null), listOf(fmtMinutes(150), fmtMinutes(45), fmtMinutes(60), fmtMinutes(null)))
        val list = listOf(RecipeSummary("ragu", "Ragù alla bolognese"), RecipeSummary("carbonara", "Spaghetti alla Carbonara"))
        assertEquals("ragu", matchRecipe(list, "ragu")?.id)
        assertEquals("carbonara", matchRecipe(list, "la carbonara")?.id)
        assertEquals("carbonara", matchRecipe(list, "spaghetti carbonara")?.id)
        assertNull(matchRecipe(list, "lasagne"))
    }

    @Test fun backendShapeDecodes() {
        val r = json.decodeFromString<Recipe>("""{"id":"ragu","title":"Ragù","servings":4,"total_min":150,"image":"ragu.jpg","source_url":"https://x",
            "video":{"kind":"mp4","url":"/api/v1/recipes/media/ragu.mp4"},"ingredients":[{"text":"500 g macinato","qty":500,"unit":"g","name":"macinato"},
            {"text":"Sale q.b.","qty":null,"unit":"","name":"Sale q.b."}],"steps":[{"text":"Sfuma","timer_s":300,"video_at_s":412},{"text":"Servi"}]}""")
        assertEquals(300, r.steps[0].timerS); assertEquals(412, r.steps[0].videoAtS); assertNull(r.steps[1].timerS)
        assertEquals("mp4", r.video?.kind); assertNull(r.ingredients[1].qty)
    }

    @Test fun theBridgesRecipeLinesBuildTheRecipeAsTheyCome() {
        val lines = listOf("T Ragù alla bolognese", "M 180", "I ış500|g|macinato di manzo", "I 1.5||cipolle", "I |q.b.|sale", "- **I 2|cucchiai|olio**",
            "S 0|Trita le verdure.", "S 120|Cuoci a fuoco basso | mescolando.", "S 0.5|Assaggia.", "S x|Servi.", "", "NO", "Z boh", "I ||")
        val r = lines.fold(Recipe(RecipeStore.TEMP, "Ragù", 4), ::recipeLine)
        assertEquals("Ragù alla bolognese", r.title); assertEquals(180, r.totalMin)
        assertEquals(listOf(Ingredient("500 g macinato di manzo", 500.0, "g", "macinato di manzo"), Ingredient("1.5 cipolle", 1.5, "", "cipolle"),
            Ingredient("sale q.b.", null, "", "sale"), Ingredient("2 cucchiai olio", 2.0, "cucchiai", "olio")), r.ingredients)
        assertEquals(listOf(Step("Trita le verdure."), Step("Cuoci a fuoco basso | mescolando.", 7200), Step("Assaggia.", 30), Step("Servi.")), r.steps) // with a "|" the first field is always the minutes
        assertEquals("750 g", r.ingredients[0].amount(r.servings, 6)) // scales like any recipe
        assertThrows(IOException::class.java) { recipeLine(r, "E ChatGPT non raggiungibile") }
    }

    @Test fun stepPhotos() {
        val r = json.decodeFromString<Recipe>("""{"id":"c","title":"C","steps":[{"text":"a","image":"/p/1.webp","images":["/p/1.webp","/p/2.webp"]},
            {"text":"b","image":"/p/3.webp"},{"text":"c"}]}""")
        assertEquals(listOf(listOf("/p/1.webp", "/p/2.webp"), listOf("/p/3.webp"), emptyList()), r.steps.map { it.photos })
    }

    /** The three real recipes on cyberhub (12 nov), checked by hand step by step. */
    @Test fun eachStepShowsTheIngredientsItUses() {
        fun load(id: String) = json.decodeFromString<Recipe>(javaClass.getResource("/recipes/$id.json")!!.readText())
        fun names(r: Recipe) = stepIngredients(r).map { s -> s.map { r.ingredients[it].name.lowercase().removePrefix("di ").substringBefore(" q.b.").substringBefore(" (") } }
        assertEquals(listOf(
            listOf("carote", "sedano", "cipolle dorate"),                     // tritate cipolla, sedano e carota
            listOf("pancetta fresca", "olio extravergine d'oliva"),
            listOf("pancetta fresca"),
            listOf("macinato di manzo"),                                      // la carne macinata; "(la cipolla non deve bruciare)" only mentioned
            listOf("doppio concentrato di pomodoro", "vino rosso"),           // not the passata
            listOf("passata di pomodoro", "brodo vegetale", "sale fino", "pepe nero"),
            listOf("sale fino", "pepe nero"),
        ), names(load("ragu-alla-bolognese")))
        assertEquals(listOf(
            listOf("spaghetti", "guanciale"),                                 // "acqua salata" is not the salt
            listOf("spaghetti", "guanciale", "tuorli"),
            listOf("pecorino romano dop", "pepe nero"),
            listOf("guanciale"),                                              // "acqua della pasta" is not the spaghetti
            listOf("spaghetti", "tuorli", "pecorino romano dop"),             // "scolate la pasta", "il composto di uova"
            listOf("spaghetti", "guanciale", "pecorino romano dop", "pepe nero"),
        ), names(load("spaghetti-alla-carbonara")))
        assertEquals(listOf(
            listOf("biscotti tipo digestive", "burro"),
            listOf("philadelphia", "panna fresca", "zucchero semolato", "bacca di vaniglia", "gelatina alimentare in fogli", "mezzo bicchiere di acqua"), // "il formaggio spalmabile"
            listOf("biscotti tipo digestive", "philadelphia", "confettura di lamponi", "qualche goccia di succo di limone", "mezzo bicchiere di acqua"),
            emptyList(),
        ), names(load("cheesecake-fredda")))
        // never inside another word: "uovo" is not in "nuovo", "sale" not in "salata"
        val r = Recipe("x", "x", ingredients = listOf(Ingredient("2 uova", 2.0, "", "uova"), Ingredient("sale q.b.", name = "sale")),
            steps = listOf(Step("Di nuovo in acqua salata."), Step("Sbatti l'uovo con il sale.")))
        assertEquals(listOf(emptyList(), listOf(0, 1)), stepIngredients(r))
    }

    @Test fun matchingIsByWholeWords() {
        val list = listOf(RecipeSummary("panettone", "Panettone"), RecipeSummary("carbonara", "Spaghetti alla Carbonara"), RecipeSummary("norma", "Pasta alla Norma"))
        assertNull(matchRecipe(list, "pane")) // not "Panettone"
        assertEquals("carbonara", matchRecipe(list, "pasta alla carbonara")?.id) // "pasta" is any pasta
        assertEquals("norma", matchRecipe(list, "pasta alla norma")?.id)
        assertEquals("norma", matchRecipe(list, "pasta")?.id) // shortcut: a lone "pasta" takes the saved pasta; say the dish for a new one
        assertEquals("carbonara", matchRecipe(list, "carbonare")?.id) // singular = plural
    }

    @Test fun movingKeepsServingsAndRecipeAndStaysInTheSteps() {
        val r = Recipe("x", "X", 4, steps = listOf(Step("a"), Step("b"), Step("c")))
        val c = Cooking(r, 0, 6)
        assertEquals(Cooking(r, 1, 6), c.moved(1))
        assertEquals(Cooking(r, 2, 6), c.moved(5))
        assertEquals(Cooking(r, 0, 6), c.moved(-1))
        assertEquals(0, Cooking(Recipe("v", "V"), 0, 4).moved(1).step) // a voice recipe still empty: step 1, never "PASSO 0"
    }

    /** §12ao: an open cancelled half-way (the voice's request changed the page's key) is not «Ricetta non disponibile». */
    @Test fun aCancelledOpenIsNotAFailure() = runBlocking {
        var failed = false
        val never = CompletableDeferred<Unit>()
        val job = launch { attempt { never.await() }.onFailure { failed = true } }
        yield(); job.cancel(); job.join()
        assertEquals(false, failed)
        assertEquals("boom", attempt<Unit> { throw IOException("boom") }.exceptionOrNull()?.message) // a real failure still is one
    }
}
