// The page's end of a talk: the microphone, the sound, and what he sees. What to do is this machine's process's to say.

const $ = (id) => document.getElementById(id);
let socket, context, microphone, mic, sent, peer, playing;
let on = false;

$("start").onclick = begin;
$("end").onclick = () => socket?.send(JSON.stringify({ type: "stop" }));

/** Opens the microphone and starts a talk; where the browser wants a click first, the button is there for it. */
async function begin() {
	if (on) return;
	on = true;
	say("");
	try {
		context = new AudioContext({ latencyHint: "interactive" });
		microphone = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
		if (context.state !== "running") await Promise.race([context.resume(), new Promise((_, late) => setTimeout(late, 1500, new Error("the browser wants a click before it makes a sound")))]);
		await context.audioWorklet.addModule("/mic.js");
		mic = new AudioWorkletNode(context, "mic", { numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1] });
		sent = context.createMediaStreamDestination();
		context.createMediaStreamSource(microphone).connect(mic).connect(sent);
		mic.port.onmessage = ({ data }) => {
			if (data.stirred) tell({ type: "stirred" });
			else if (data.level !== undefined) $("level").style.setProperty("--level", Math.max(0, Math.min(1, (data.level + 60) / 45)));
		};
		connect();
	} catch (error) {
		stop();
		say(error.name === "NotAllowedError" ? "The browser does not let this page hear you: allow the microphone, then start." : `${error.message}: press start.`);
	}
}

function connect() {
	socket = new WebSocket(location.origin.replace(/^http/, "ws"));
	socket.binaryType = "arraybuffer";
	socket.onopen = () => {
		tell({ type: "ready" });
		chime(660, 880);
		document.body.dataset.on = "";
		document.title = "● listening";
	};
	socket.onclose = () => {
		if (!on) return;
		stop();
		say("The talk's process is gone; start it again with hv talk.");
	};
	socket.onmessage = ({ data }) => {
		if (typeof data !== "string") return playing?.play(data);
		const message = JSON.parse(data);
		({ offer, accept, stream, hush: () => playing?.hush(), hangup, state: ({ view }) => draw(view), show, over })[message.type]?.(message);
	};
}
const tell = (message) => socket?.readyState === WebSocket.OPEN && socket.send(JSON.stringify(message));

/** Closes the microphone and all sound. */
function stop() {
	on = false;
	hangup();
	for (const track of microphone?.getTracks() ?? []) track.stop();
	chime(880, 440);
	const closing = context;
	setTimeout(() => closing?.close(), 600);
	context = microphone = mic = undefined;
	delete document.body.dataset.on;
	document.title = "talk";
	const last = socket;
	socket = undefined;
	last?.close();
}

function over({ view }) {
	draw(view);
	stop();
}

/** Two notes: up as the microphone opens, down as it closes. */
function chime(...notes) {
	if (context?.state !== "running") return;
	notes.forEach((note, i) => {
		const tone = new OscillatorNode(context, { frequency: note });
		const loud = new GainNode(context, { gain: 0 });
		const at = context.currentTime + 0.02 + i * 0.13;
		loud.gain.setValueAtTime(0, at);
		loud.gain.linearRampToValueAtTime(0.12, at + 0.02);
		loud.gain.exponentialRampToValueAtTime(0.0005, at + 0.24);
		tone.connect(loud).connect(context.destination);
		tone.start(at);
		tone.stop(at + 0.26);
	});
}

// WebRTC: the voice's service is at the other end.
async function offer() {
	letGo();
	const mine = (peer = new RTCPeerConnection());
	mine.createDataChannel("oai-events");
	mine.addTrack(sent.stream.getAudioTracks()[0], sent.stream);
	mine.ontrack = ({ streams, track }) => {
		$("voice").srcObject = streams[0] ?? new MediaStream([track]);
		$("voice").play().catch((error) => say(`The browser plays no sound: ${error.message}`));
	};
	mine.onconnectionstatechange = () => mine.connectionState === "connected" && mic?.port.postMessage({ open: true });
	await mine.setLocalDescription(await mine.createOffer());
	if (mine.iceGatheringState !== "complete")
		await new Promise((done) => {
			mine.onicegatheringstatechange = () => mine.iceGatheringState === "complete" && done();
			setTimeout(done, 1500);
		});
	tell({ type: "offered", sdp: mine.localDescription.sdp });
}
const accept = ({ sdp }) => peer?.setRemoteDescription({ type: "answer", sdp });

function hangup() {
	letGo();
	mic?.port.postMessage({ open: false });
}
function letGo() {
	peer?.close();
	peer = undefined;
	playing?.stop();
	playing = undefined;
	$("voice").srcObject = null;
}

// PCM: this machine's process is at the other end, and speaks to the service.
function stream({ hears, speaks }) {
	letGo();
	const own = new AudioContext({ sampleRate: hears });
	const from = own.createMediaStreamSource(sent.stream);
	const take = own.audioWorklet
		.addModule(URL.createObjectURL(new Blob([`registerProcessor("take", class extends AudioWorkletProcessor { constructor() { super(); this.kept = []; } process([input]) { if (input[0]) { this.kept.push(...input[0]); if (this.kept.length >= ${hears / 25}) { const pcm = Int16Array.from(this.kept, (x) => Math.max(-1, Math.min(1, x)) * 32767); this.port.postMessage(pcm.buffer, [pcm.buffer]); this.kept = []; } } return true; } })`], { type: "text/javascript" })))
		.then(() => {
			const node = new AudioWorkletNode(own, "take", { numberOfOutputs: 0 });
			node.port.onmessage = ({ data }) => socket?.readyState === WebSocket.OPEN && socket.send(data);
			from.connect(node);
			mic?.port.postMessage({ open: true });
		});
	// Through an audio element, as the browser's echo cancelling wants it.
	const out = context.createMediaStreamDestination();
	$("voice").srcObject = out.stream;
	$("voice").play();
	let at = 0;
	let queued = [];
	playing = {
		play(data) {
			const pcm = new Int16Array(data);
			const buffer = context.createBuffer(1, pcm.length, speaks);
			buffer.getChannelData(0).set(Float32Array.from(pcm, (x) => x / 32768));
			const source = new AudioBufferSourceNode(context, { buffer });
			source.connect(out);
			at = Math.max(at, context.currentTime + 0.04);
			source.start(at);
			at += buffer.duration;
			queued.push(source);
			source.onended = () => (queued = queued.filter((one) => one !== source));
		},
		hush() {
			for (const source of queued) source.stop();
			queued = [];
			at = 0;
		},
		stop() {
			this.hush();
			take.finally(() => own.close());
		},
	};
}

function show({ href, text }) {
	$("shown").hidden = false;
	$("frame").src = href;
	$("link").href = href;
	$("link").textContent = text;
}

const say = (text) => ($("trouble").textContent = text);

function draw(view) {
	say(view.trouble ?? "");
	document.body.dataset.line = view.line;
	$("current").textContent = view.current?.title ?? "";
	$("left").textContent = view.left ? `${view.left} wait on you` : "nothing waits on you";
	$("cost").textContent = `$${view.usd.toFixed(2)}`;
	$("lines").replaceChildren(...view.lines.map(({ who, text }) => Object.assign(document.createElement("p"), { className: who, textContent: text })));
	$("lines").scrollTop = $("lines").scrollHeight;
	const fates = { held: "taking it in", asks: "waits for your yes", sending: "on its way", sent: "reached its session", unsent: "did not arrive" };
	$("answers").replaceChildren(
		...view.answers.map(({ item, words, fate, why }) => {
			const row = document.createElement("li");
			row.className = fate;
			row.append(Object.assign(document.createElement("b"), { textContent: item }), Object.assign(document.createElement("q"), { textContent: words }), Object.assign(document.createElement("span"), { textContent: why ? `${fates[fate]}: ${why}` : fates[fate] }));
			return row;
		}),
	);
}

begin();
