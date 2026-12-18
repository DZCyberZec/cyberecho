package it.cyberzec.cybertick

import org.junit.Assert.assertEquals
import org.junit.Test

/** §12ae: a recipe found on a site (cucina-app recipe_search) and the cover of one written by ChatGPT. */
class WebRecipeTest {
    @Test fun aSiteRecipeDecodesWithItsSiteAndPhotoPaths() {
        val r = json.decodeFromString<Recipe>("""{"id":"web-0123456789ab","title":"Pasta alla Norma","servings":4,"source_url":"https://ricette.giallozafferano.it/Spaghetti-alla-Norma.html",
            "video":null,"site":"GialloZafferano","image":"/api/v1/recipes/media/web-0123456789ab.cover.webp","ingredients":[{"text":"Melanzane 600 g","qty":600,"unit":"g","name":"Melanzane"}],
            "steps":[{"text":"Friggete.","image":"/api/v1/recipes/media/web-0123456789ab.s1.1.webp","images":["/api/v1/recipes/media/web-0123456789ab.s1.1.webp","/api/v1/recipes/media/web-0123456789ab.s1.2.webp"]}]}""")
        assertEquals("GialloZafferano", r.site)
        assertEquals(2, r.steps[0].photos.size)
        assertEquals(true, r.image!!.startsWith("/"))
    }

    @Test fun aRecipeWithoutPhotoGetsItsKindOfDish() {
        assertEquals("🍝", dishEmoji("Pasta alla Norma"))
        assertEquals("🍝", dishEmoji("Ragù alla bolognese"))
        assertEquals("🍰", dishEmoji("Tiramisù"))
        assertEquals("🍲", dishEmoji("Zuppa di cipolle"))
        assertEquals("🐟", dishEmoji("Salmone al forno"))
        assertEquals("☕", dishEmoji("Caffè con la moka"))
        assertEquals("🍽️", dishEmoji("Qualcosa di nuovo"))
    }
}
