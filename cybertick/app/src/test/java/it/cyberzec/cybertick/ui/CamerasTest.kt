package it.cyberzec.cybertick.ui

import it.cyberzec.cybertick.json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class CamerasTest {
    private val cams = listOf("ingresso" to "Ingresso", "retro" to "Retro")

    @Test fun parsesTheServerList() {
        val got = parseCameras("""{"cameras":[{"id":"ingresso","name":"Ingresso","online":true,"rtsp":"rtsp://u:p@h:8554/ingresso","hls":"h","snapshot":"api/v1/cameras/ingresso/snapshot.jpg"},{"name":"no id"},{"id":"retro"}]}""")
        assertEquals(listOf("ingresso", "retro"), got.map { it.id })
        assertEquals(true, got[0].online)
        assertEquals("retro", got[1].name)
        assertEquals(false, got[1].online)
        assertEquals("api/v1/cameras/retro/snapshot.jpg", got[1].snapshot)
        assertEquals(emptyList<Cam>(), parseCameras("""{"error":"not found"}"""))
    }

    @Test fun matchesWhatPeopleSay() {
        assertEquals("ingresso", matchCamera(cams, "l'ingresso"))
        assertEquals("ingresso", matchCamera(cams, "la telecamera dell'Ingresso"))
        assertEquals("retro", matchCamera(cams, "il retro"))
        assertEquals("retro", matchCamera(cams, "Retro"))
        assertEquals("retro", matchCamera(cams, "telecamera del retro"))
        assertNull(matchCamera(cams, "il garage"))
        assertEquals(cams, profileCameras(json.parseToJsonElement("""{"cameras":[{"id":"ingresso","name":"Ingresso"},{"id":"retro","name":"Retro"},{"x":1}]}""")))
    }

    @Test fun hlsCredentialsBecomeABasicHeader() {
        val (url, auth) = splitAuth("http://bombecam:p%40ss%2Fw0rd@192.168.1.70:8890/retro/index.m3u8")
        assertEquals("http://192.168.1.70:8890/retro/index.m3u8", url)
        assertEquals("Basic " + java.util.Base64.getEncoder().encodeToString("bombecam:p@ss/w0rd".toByteArray()), auth)
        assertEquals("http://h:8890/a@b" to null, splitAuth("http://h:8890/a@b"))
    }
}
