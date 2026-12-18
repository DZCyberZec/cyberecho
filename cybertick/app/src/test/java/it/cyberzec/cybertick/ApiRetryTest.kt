package it.cyberzec.cybertick

import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.SocketPolicy
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test
import java.io.IOException

/**
 * OkHttp retries a request whose pooled (reused) connection dies, by default, and a POST the server already acted on
 * (shopping, scenes, acks) must not go twice: each test first warms the connection.
 */
class ApiRetryTest {
    private val server = MockWebServer().apply { start() }
    private val api = Api("http://127.0.0.1:${server.port}", "tok")

    private fun warm() { server.enqueue(MockResponse().setBody("{}")); api.call(api.get("api/v1/state")) }

    @After fun stop() = server.shutdown()

    @Test fun aPostWhoseConnectionDropsAfterTheRequestIsNotSentAgain() {
        warm()
        server.enqueue(MockResponse().setSocketPolicy(SocketPolicy.DISCONNECT_AFTER_REQUEST)) // the server read it, then no answer
        server.enqueue(MockResponse().setBody("{}"))
        assertThrows(IOException::class.java) { api.post("api/v1/shopping/items", """{"name":"latte"}""") }
        assertEquals(2, server.requestCount) // the warm-up and the one POST
    }

    @Test fun aPostAfterAServerThatClosesEveryConnectionGoesThrough() {
        // cucina-app (HTTP/1.0) closes after each reply; OkHttp still pools the connection, so a POST must open its own
        server.enqueue(MockResponse().setBody("{}").setSocketPolicy(SocketPolicy.DISCONNECT_AT_END))
        api.call(api.get("api/v1/state"))
        server.enqueue(MockResponse().setBody("""{"commands":[]}"""))
        assertEquals("""{"commands":[]}""", api.post("api/v1/heartbeat", "{}"))
        assertEquals(2, server.requestCount)
    }

    @Test fun aGetStillRetriesOnADroppedConnection() {
        warm()
        server.enqueue(MockResponse().setSocketPolicy(SocketPolicy.DISCONNECT_AFTER_REQUEST))
        server.enqueue(MockResponse().setBody("""{"ok":true}"""))
        assertEquals("""{"ok":true}""", api.call(api.get("api/v1/state")))
        assertEquals(3, server.requestCount) // the warm-up, the dropped one, its retry
    }
}
