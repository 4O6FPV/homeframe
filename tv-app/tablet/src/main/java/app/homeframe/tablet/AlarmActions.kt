package app.homeframe.tablet

import android.content.Context
import android.util.Log
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/**
 * Snooze and Dismiss from the native ring, to the server's device endpoints
 * (`POST /api/agent/alarms/{id}/snooze|dismiss`). Every press goes into the queue in
 * [Prefs] first and leaves it only once the server has settled it ([AlarmQueue.settled]),
 * so a press made offline reaches the server after the next heartbeat that gets through.
 */
object AlarmActions {
    private const val TAG = "HfAlarm"
    /** Also runs the ring's server checks ([AlarmRinging]). */
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val sending = Mutex()
    private var ownClient: AgentClient? = null

    fun send(ctx: Context, id: String, kind: String) {
        Prefs.init(ctx)
        edit { AlarmQueue.add(it, AlarmAction(id, kind, System.currentTimeMillis())) }
        scope.launch { drain(client()) }
    }

    /** Sends what is queued, oldest first; stops at the first press the server did not take. */
    suspend fun drain(client: AgentClient) = sending.withLock {
        val now = System.currentTimeMillis()
        val queue = edit { AlarmQueue.prune(it, now) }
        for (a in queue) {
            val code = client.alarmAction(a.id, a.kind, a.atMs)
            if (!AlarmQueue.settled(code)) {
                Log.i(TAG, "alarm ${a.kind} not taken yet (${code ?: "offline"}); kept for the next heartbeat")
                break
            }
            edit { AlarmQueue.remove(it, a) }
        }
    }

    fun pending(): Boolean = AlarmQueue.parse(Prefs.alarmQueue).isNotEmpty()

    /** The alarms with a press still on its way: answered here, whatever the server says yet. */
    fun queuedIds(): Set<String> = AlarmQueue.parse(Prefs.alarmQueue).map { it.id }.toSet()

    @Synchronized
    private fun edit(change: (List<AlarmAction>) -> List<AlarmAction>): List<AlarmAction> {
        val q = change(AlarmQueue.parse(Prefs.alarmQueue))
        Prefs.alarmQueue = AlarmQueue.toJson(q)
        return q
    }

    /** A client of our own: a press (or a ring) can come while the agent service is not running. */
    @Synchronized
    fun client(): AgentClient =
        (ownClient ?: AgentClient({ Prefs.panelToken }, Prefs.serverUrl).also { ownClient = it })
            .also { it.baseUrl = Prefs.serverUrl }
}
