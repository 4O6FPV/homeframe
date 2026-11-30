/*
 * Ported from Ava (https://github.com/brownard/Ava), Copyright 2025 Brownard,
 * licensed under the Apache License, Version 2.0 (tv-app/third_party/ava/LICENSE).
 * Modified for Homeframe: one file for the server, the client connection and the
 * accept helper; Timber replaced by VLog; the bind address is the wildcard.
 */
package app.homeframe.tablet.voice

import app.homeframe.esphomeproto.AsynchronousCodedChannel
import com.google.protobuf.MessageLite
import kotlinx.coroutines.CancellableContinuation
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.flow.flatMapConcat
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.flow.getAndUpdate
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.onCompletion
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.io.IOException
import java.net.InetSocketAddress
import java.nio.channels.AsynchronousCloseException
import java.nio.channels.AsynchronousServerSocketChannel
import java.nio.channels.AsynchronousSocketChannel
import java.nio.channels.CompletionHandler
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

/** The ESPHome native API's port, where Home Assistant connects. */
const val DEFAULT_SERVER_PORT = 6053

class ServerException(message: String?, cause: Throwable? = null) : Throwable(message, cause)

interface Server : AutoCloseable {
    /** Whether a client (Home Assistant) is connected now. */
    val isConnected: Flow<Boolean>

    /** Listens for clients; the flow is every message the current client sends. */
    fun start(port: Int = DEFAULT_SERVER_PORT): Flow<MessageLite>

    fun disconnectCurrentClient()

    suspend fun sendMessage(message: MessageLite)
}

/** One client at a time: a new connection replaces the last (Home Assistant reconnecting). */
@OptIn(kotlinx.coroutines.ExperimentalCoroutinesApi::class)
class ServerImpl(private val dispatcher: CoroutineDispatcher = Dispatchers.IO) : Server {
    private val serverRef = AtomicReference<AsynchronousServerSocketChannel?>(null)
    private val connection = MutableStateFlow<ClientConnection?>(null)
    override val isConnected = connection.map { it != null }

    override fun start(port: Int) = acceptClients(port)
        .catch { throw ServerException(it.message, it) }
        .flatMapConcat { connectClient(it) }
        .catch {
            if (it is ServerException) throw it
            VLog.e("client connection error", it)
        }
        .flowOn(dispatcher)

    override fun disconnectCurrentClient() {
        connection.value?.let { disconnectClient(it) }
    }

    private fun acceptClients(port: Int) = flow {
        var server: AsynchronousServerSocketChannel? = null
        try {
            server = AsynchronousServerSocketChannel.open()
            if (!serverRef.compareAndSet(null, server)) error("Server already started")
            server.bind(InetSocketAddress(port))
            while (true) emit(server.acceptAsync())
        } finally {
            server?.close()
            serverRef.compareAndSet(server, null)
        }
    }

    private fun connectClient(socket: AsynchronousSocketChannel): Flow<MessageLite> {
        val client = ClientConnection(socket)
        VLog.i("Home Assistant connected from ${runCatching { socket.remoteAddress }.getOrNull()}")
        connection.getAndUpdate { client }?.close()
        return client.readMessages().onCompletion { disconnectClient(client) }
    }

    private fun disconnectClient(client: ClientConnection) {
        client.close()
        if (connection.compareAndSet(client, null)) VLog.i("Home Assistant disconnected")
    }

    override suspend fun sendMessage(message: MessageLite): Unit = withContext(dispatcher) {
        connection.value?.sendMessage(message)
    }

    override fun close() {
        connection.getAndUpdate { null }?.close()
        serverRef.getAndSet(null)?.close()
    }
}

class ClientConnection(socket: AsynchronousSocketChannel) : AutoCloseable {
    private val isClosed = AtomicBoolean(false)
    private val channel = AsynchronousCodedChannel(socket)
    private val sendMutex = Mutex()

    fun readMessages() = flow {
        while (true) emit(channel.readMessage())
    }.catch {
        // An encrypted hello (indicator 1) from a client that wants a key ends here too.
        if (it !is IOException && it !is IllegalStateException) throw it
        if (!isClosed.get()) VLog.w("reading from Home Assistant stopped", it)
    }

    suspend fun sendMessage(message: MessageLite) {
        // One write at a time: audio and events interleave from different coroutines.
        sendMutex.withLock {
            try {
                channel.writeMessage(message)
            } catch (e: IOException) {
                if (!isClosed.get()) VLog.w("writing to Home Assistant failed", e)
            }
        }
    }

    override fun close() {
        if (isClosed.compareAndSet(false, true)) channel.close()
    }
}

suspend fun AsynchronousServerSocketChannel.acceptAsync(): AsynchronousSocketChannel =
    suspendCancellableCoroutine { cont -> accept(cont, AcceptHandler) }

private object AcceptHandler : CompletionHandler<AsynchronousSocketChannel, CancellableContinuation<AsynchronousSocketChannel>> {
    override fun completed(result: AsynchronousSocketChannel, cont: CancellableContinuation<AsynchronousSocketChannel>) {
        cont.resume(result)
    }

    override fun failed(ex: Throwable, cont: CancellableContinuation<AsynchronousSocketChannel>) {
        if (ex is AsynchronousCloseException && cont.isCancelled) return
        cont.resumeWithException(ex)
    }
}
