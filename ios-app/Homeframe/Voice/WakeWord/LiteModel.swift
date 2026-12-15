import Foundation

/// A TensorFlow Lite model run in plain Swift: just what microWakeWord's
/// streaming wake word models are made of, so the app needs no model runtime
/// package (no TensorFlow Lite build for iOS, nothing to license or vendor).
///
/// The models are int8, with their streaming state in resource variables:
/// CALL_ONCE, VAR_HANDLE, READ_VARIABLE, ASSIGN_VARIABLE, RESHAPE,
/// CONCATENATION, STRIDED_SLICE, SPLIT_V, CONV_2D, DEPTHWISE_CONV_2D,
/// FULLY_CONNECTED, LOGISTIC and QUANTIZE. The arithmetic is TensorFlow
/// Lite's reference kernels' (`reference_integer_ops`, gemmlowp's rounding),
/// so up to the last layer the numbers are TensorFlow Lite's own, to the bit
/// (WakeWordTests checks that against the reference interpreter). LOGISTIC
/// uses the lookup table TensorFlow Lite's optimized kernels use, as the
/// Android app's LiteRT does. A model with anything else is refused when it
/// loads (`LiteModel.Failure.unsupported`).
final class LiteModel {
    enum Failure: Error, Equatable {
        case malformed(String)
        case unsupported(String)
    }

    /// The input tensor: shape, and its quantization.
    let inputShape: [Int]
    let inputScale: Float
    let inputZeroPoint: Int
    /// The output: one value's quantization (uint8 or int8 as the model says).
    let outputScale: Float
    let outputZeroPoint: Int
    /// The value before the last LOGISTIC, after the last `invoke` (int8; for the tests).
    private(set) var logit: Int8 = 0

    private var graphs: [Graph]
    private var variables: [String: [Int8]] = [:]
    private var initialized = false

    init(_ data: Data) throws {
        let fb = Flat(Array(data))
        let model = try fb.root()
        let codes = try model.tables(1).map { code -> Int in
            // `builtin_code` (int32) since schema 3a; the deprecated int8 before it.
            max(try code.int(3, size: 4, default: 0), try code.int(0, size: 1, default: 0))
        }
        let buffers = try model.tables(4)
        let raw = try model.tables(2)
        guard !raw.isEmpty else { throw Failure.malformed("no subgraph") }
        var parsed: [Graph] = []
        for table in raw {
            parsed.append(try Graph.parse(table, codes: codes, buffers: buffers))
        }
        graphs = parsed
        let main = graphs[0]
        guard main.inputs.count == 1, main.outputs.count == 1 else { throw Failure.unsupported("inputs/outputs") }
        let input = main.tensors[main.inputs[0]]
        let output = main.tensors[main.outputs[0]]
        guard input.type == .int8, output.type == .int8 || output.type == .uint8,
              let inScale = input.scales.first, let outScale = output.scales.first else {
            throw Failure.unsupported("input or output type")
        }
        inputShape = input.shape
        inputScale = inScale
        inputZeroPoint = input.zeroPoints.first ?? 0
        outputScale = outScale
        outputZeroPoint = output.zeroPoints.first ?? 0
        for index in graphs.indices { try graphs[index].prepare(index: index, graphs: graphs) }
    }

    /// How many int8 values one `invoke` takes.
    var inputCount: Int { inputShape.reduce(1, *) }

    /// The streaming state back to where the model starts.
    func reset() {
        variables = [:]
        initialized = false
    }

    /// One step: `input` (quantized, `inputCount` values) in, the output's raw value out.
    func invoke(_ input: [Int8]) throws -> Int {
        precondition(input.count == inputCount)
        try run(0, input: input)
        let main = graphs[0]
        let out = main.values[main.outputs[0]]
        guard let first = out.first else { throw Failure.malformed("no output") }
        return main.tensors[main.outputs[0]].type == .uint8 ? Int(UInt8(bitPattern: first)) : Int(first)
    }

    /// The probability of the last `invoke`'s raw output.
    func probability(_ raw: Int) -> Float { Float(raw - outputZeroPoint) * outputScale }

    private func run(_ index: Int, input: [Int8]? = nil) throws {
        if let input { graphs[index].values[graphs[index].inputs[0]] = input }
        for step in graphs[index].steps {
            switch step {
            case .skip:
                continue
            case .callOnce(let other):
                guard !initialized else { continue }
                initialized = true
                try run(other)
            case .read(let name, let output):
                guard let value = variables[name] else { throw Failure.malformed("variable read before set") }
                graphs[index].values[output] = value
            case .assign(let name, let input):
                variables[name] = graphs[index].values[input]
            case .copy(let from, let to):
                graphs[index].values[to] = graphs[index].values[from]
            case .concat(let inputs, let output, let outer, let chunks):
                var out: [Int8] = []
                out.reserveCapacity(graphs[index].tensors[output].count)
                for o in 0..<outer {
                    for (input, chunk) in zip(inputs, chunks) {
                        out.append(contentsOf: graphs[index].values[input][(o * chunk)..<((o + 1) * chunk)])
                    }
                }
                graphs[index].values[output] = out
            case .split(let input, let outputs, let outer, let whole, let chunks):
                let source = graphs[index].values[input]
                var offset = 0
                for (output, chunk) in zip(outputs, chunks) {
                    var out: [Int8] = []
                    out.reserveCapacity(outer * chunk)
                    for o in 0..<outer {
                        let start = o * whole + offset
                        out.append(contentsOf: source[start..<(start + chunk)])
                    }
                    graphs[index].values[output] = out
                    offset += chunk
                }
            case .slice(let s):
                graphs[index].values[s.output] = Kernels.slice(graphs[index].values[s.input], s)
            case .conv(let c):
                graphs[index].values[c.output] = Kernels.conv(graphs[index].values[c.input], c)
            case .fullyConnected(let f):
                graphs[index].values[f.output] = Kernels.fullyConnected(graphs[index].values[f.input], f)
            case .lookup(let input, let output, let table, let isLogistic):
                let source = graphs[index].values[input]
                if isLogistic, let first = source.first { logit = first }
                graphs[index].values[output] = source.map { table[Int($0) + 128] }
            }
        }
    }
}

// MARK: - the graph

private enum DType: Int {
    case float32 = 0, int32 = 2, uint8 = 3, int64 = 4, int8 = 9, resource = 13
}

private struct Tensor {
    var shape: [Int]
    var type: DType?
    var scales: [Float]
    var zeroPoints: [Int]
    var quantizedDimension: Int
    /// A constant's bytes.
    var data: [UInt8]?
    var count: Int { shape.reduce(1, *) }

    var int8s: [Int8]? { data.map { $0.map { Int8(bitPattern: $0) } } }

    var int32s: [Int32]? {
        guard let data, data.count % 4 == 0 else { return nil }
        // Split up: older Xcode (16.x) can't type-check the one-line form in time.
        return stride(from: 0, to: data.count, by: 4).map { (i: Int) -> Int32 in
            let b0 = UInt32(data[i])
            let b1: UInt32 = UInt32(data[i + 1]) << 8
            let b2: UInt32 = UInt32(data[i + 2]) << 16
            let b3: UInt32 = UInt32(data[i + 3]) << 24
            return Int32(bitPattern: b0 | b1 | b2 | b3)
        }
    }
}

private struct Operator {
    var code: Int
    var inputs: [Int]
    var outputs: [Int]
    var options: Flat.Table?
}

private enum Builtin {
    static let concatenation = 2, conv = 3, depthwise = 4, fullyConnected = 9, logistic = 14
    static let reshape = 22, stridedSlice = 45, splitV = 102, quantize = 114
    static let callOnce = 129, varHandle = 142, readVariable = 143, assignVariable = 144
}

private struct Graph {
    var tensors: [Tensor]
    var operators: [Operator]
    var inputs: [Int]
    var outputs: [Int]
    var values: [[Int8]]
    var steps: [Step] = []

    static func parse(_ table: Flat.Table, codes: [Int], buffers: [Flat.Table]) throws -> Graph {
        var tensors: [Tensor] = []
        for t in try table.tables(0) {
            let buffer = try t.int(2, size: 4, default: 0)
            var data: [UInt8]?
            if buffer > 0 {
                guard buffer < buffers.count else { throw LiteModel.Failure.malformed("buffer index") }
                let bytes = try buffers[buffer].bytes(0)
                if !bytes.isEmpty { data = bytes }
            }
            let q = try t.table(4)
            tensors.append(Tensor(
                shape: try t.ints(0),
                type: DType(rawValue: try t.int(1, size: 1, default: 0)),
                scales: try q?.floats(2) ?? [],
                zeroPoints: try q?.longs(3) ?? [],
                quantizedDimension: try q?.int(6, size: 4, default: 0) ?? 0,
                data: data))
        }
        var operators: [Operator] = []
        for o in try table.tables(3) {
            let opcode = try o.int(0, size: 4, default: 0)
            guard opcode < codes.count else { throw LiteModel.Failure.malformed("opcode index") }
            operators.append(Operator(code: codes[opcode], inputs: try o.ints(1), outputs: try o.ints(2),
                                      options: try o.table(4)))
        }
        let values = tensors.map { tensor -> [Int8] in
            tensor.type == .int8 || tensor.type == .uint8 ? (tensor.int8s ?? []) : []
        }
        let graph = Graph(tensors: tensors, operators: operators, inputs: try table.ints(1),
                          outputs: try table.ints(2), values: values)
        let all = graph.inputs + graph.outputs + operators.flatMap { $0.inputs + $0.outputs }
        guard all.allSatisfy({ $0 == -1 || (0..<tensors.count).contains($0) }) else {
            throw LiteModel.Failure.malformed("tensor index")
        }
        return graph
    }

    /// Each operator as a step with everything worked out beforehand.
    mutating func prepare(index: Int, graphs: [Graph]) throws {
        var handles: [Int: String] = [:]
        steps = try operators.map { (op) throws -> Step in
            func tensor(_ i: Int) throws -> Tensor {
                guard i >= 0 else { throw LiteModel.Failure.unsupported("optional tensor") }
                return tensors[i]
            }
            func int8(_ i: Int) throws {
                let t = try tensor(i)
                guard t.type == .int8 else { throw LiteModel.Failure.unsupported("non-int8 tensor in op \(op.code)") }
            }
            switch op.code {
            case Builtin.callOnce:
                let other = try op.options?.int(0, size: 4, default: 0) ?? 0
                guard other > 0, other < graphs.count, other != index else {
                    throw LiteModel.Failure.malformed("CALL_ONCE graph")
                }
                return .callOnce(other)
            case Builtin.varHandle:
                let container = try op.options?.string(0) ?? ""
                let name = try op.options?.string(1) ?? ""
                handles[op.outputs[0]] = container + "/" + name
                return .skip
            case Builtin.readVariable, Builtin.assignVariable:
                guard let name = handles[op.inputs[0]] else { throw LiteModel.Failure.malformed("variable handle") }
                if op.code == Builtin.readVariable {
                    try int8(op.outputs[0])
                    return .read(name, output: op.outputs[0])
                }
                try int8(op.inputs[1])
                return .assign(name, input: op.inputs[1])
            case Builtin.reshape:
                try int8(op.inputs[0])
                return .copy(from: op.inputs[0], to: op.outputs[0])
            case Builtin.concatenation:
                let output = try tensor(op.outputs[0])
                let rank = output.shape.count
                var axis = try op.options?.int(0, size: 4, default: 0) ?? 0
                if axis < 0 { axis += rank }
                guard (0..<rank).contains(axis) else { throw LiteModel.Failure.malformed("concat axis") }
                let outer = output.shape[..<axis].reduce(1, *)
                var chunks: [Int] = []
                for i in op.inputs {
                    let t = try tensor(i)
                    try int8(i)
                    guard t.shape.count == rank, t.scales == output.scales, t.zeroPoints == output.zeroPoints else {
                        throw LiteModel.Failure.unsupported("concat of differently quantized tensors")
                    }
                    chunks.append(t.shape[axis...].reduce(1, *))
                }
                return .concat(op.inputs, output: op.outputs[0], outer: outer, chunks: chunks)
            case Builtin.splitV:
                let input = try tensor(op.inputs[0])
                try int8(op.inputs[0])
                guard let sizes = try tensor(op.inputs[1]).int32s, let axisValue = try tensor(op.inputs[2]).int32s?.first else {
                    throw LiteModel.Failure.unsupported("SPLIT_V without constant sizes")
                }
                let rank = input.shape.count
                var axis = Int(axisValue)
                if axis < 0 { axis += rank }
                guard (0..<rank).contains(axis) else { throw LiteModel.Failure.malformed("split axis") }
                let inner = input.shape[(axis + 1)...].reduce(1, *)
                var counts = sizes.map(Int.init)
                if let free = counts.firstIndex(of: -1) {
                    counts[free] = input.shape[axis] - counts.filter { $0 >= 0 }.reduce(0, +)
                }
                guard counts.reduce(0, +) == input.shape[axis], counts.count == op.outputs.count else {
                    throw LiteModel.Failure.malformed("split sizes")
                }
                return .split(op.inputs[0], outputs: op.outputs, outer: input.shape[..<axis].reduce(1, *),
                              whole: input.shape[axis] * inner, chunks: counts.map { $0 * inner })
            case Builtin.stridedSlice:
                try int8(op.inputs[0])
                return .slice(try SliceStep(op, tensors: tensors))
            case Builtin.conv, Builtin.depthwise:
                try int8(op.inputs[0])
                try int8(op.inputs[1])
                try int8(op.outputs[0])
                return .conv(try ConvStep(op, tensors: tensors))
            case Builtin.fullyConnected:
                try int8(op.inputs[0])
                try int8(op.inputs[1])
                try int8(op.outputs[0])
                return .fullyConnected(try FullyConnectedStep(op, tensors: tensors))
            case Builtin.logistic, Builtin.quantize:
                let input = try tensor(op.inputs[0])
                let output = try tensor(op.outputs[0])
                try int8(op.inputs[0])
                guard output.type == .int8 || output.type == .uint8,
                      let inScale = input.scales.first, let outScale = output.scales.first else {
                    throw LiteModel.Failure.unsupported("\(op.code) types")
                }
                let inZero = input.zeroPoints.first ?? 0
                let outZero = output.zeroPoints.first ?? 0
                let (low, high) = output.type == .uint8 ? (0, 255) : (-128, 127)
                let table: [Int8]
                if op.code == Builtin.logistic {
                    table = Kernels.logisticTable(inScale: inScale, inZero: inZero, outScale: outScale,
                                                  outZero: outZero, low: low, high: high)
                } else {
                    let (multiplier, shift) = Quant.multiplier(Double(inScale) / Double(outScale))
                    table = (-128...127).map { value in
                        let scaled = Quant.multiply(Int32(value - inZero), multiplier, shift) + Int32(outZero)
                        let clamped = Int(min(max(scaled, Int32(low)), Int32(high)))
                        return Int8(truncatingIfNeeded: clamped)
                    }
                }
                return .lookup(op.inputs[0], output: op.outputs[0], table: table, isLogistic: op.code == Builtin.logistic)
            default:
                throw LiteModel.Failure.unsupported("operator \(op.code)")
            }
        }
    }
}

private enum Step {
    case skip
    case callOnce(Int)
    case read(String, output: Int)
    case assign(String, input: Int)
    case copy(from: Int, to: Int)
    case concat([Int], output: Int, outer: Int, chunks: [Int])
    case split(Int, outputs: [Int], outer: Int, whole: Int, chunks: [Int])
    case slice(SliceStep)
    case conv(ConvStep)
    case fullyConnected(FullyConnectedStep)
    /// LOGISTIC or QUANTIZE: one value in, one out, by a table of all 256.
    case lookup(Int, output: Int, table: [Int8], isLogistic: Bool)
}

/// The activation's clamp, as TensorFlow Lite works it out for int8.
private func activationRange(_ activation: Int, scale: Float, zero: Int) throws -> (Int32, Int32) {
    func q(_ v: Float) -> Int32 { Int32(zero) + Int32((v / scale).rounded()) }
    switch activation {
    case 0: return (-128, 127)
    case 1: return (max(-128, q(0)), 127)
    case 2: return (max(-128, q(-1)), min(127, q(1)))
    case 3: return (max(-128, q(0)), min(127, q(6)))
    default: throw LiteModel.Failure.unsupported("activation \(activation)")
    }
}

private struct SliceStep {
    var input: Int
    var output: Int
    /// In four dimensions (leading ones added): the input's shape, start, stride and the output's shape.
    var shape: [Int]
    var start: [Int]
    var stride: [Int]
    var count: [Int]

    init(_ op: Operator, tensors: [Tensor]) throws {
        input = op.inputs[0]
        output = op.outputs[0]
        let inShape = tensors[op.inputs[0]].shape
        guard op.inputs.count == 4, let begin = tensors[op.inputs[1]].int32s, let end = tensors[op.inputs[2]].int32s,
              let strides = tensors[op.inputs[3]].int32s, begin.count == inShape.count, end.count == inShape.count,
              strides.count == inShape.count, inShape.count <= 4 else {
            throw LiteModel.Failure.unsupported("STRIDED_SLICE without constant ranges")
        }
        let beginMask = try op.options?.int(0, size: 4, default: 0) ?? 0
        let endMask = try op.options?.int(1, size: 4, default: 0) ?? 0
        let ellipsis = try op.options?.int(2, size: 4, default: 0) ?? 0
        let newAxis = try op.options?.int(3, size: 4, default: 0) ?? 0
        let shrink = try op.options?.int(4, size: 4, default: 0) ?? 0
        let offset = try op.options?.int(5, size: 1, default: 0) ?? 0
        guard ellipsis == 0, newAxis == 0, offset == 0 else { throw LiteModel.Failure.unsupported("STRIDED_SLICE masks") }
        let pad = 4 - inShape.count
        shape = Array(repeating: 1, count: pad) + inShape
        start = Array(repeating: 0, count: 4)
        stride = Array(repeating: 1, count: 4)
        count = Array(repeating: 1, count: 4)
        for axis in 0..<inShape.count {
            let dim = inShape[axis]
            let step = Int(strides[axis])
            guard step != 0 else { throw LiteModel.Failure.malformed("zero stride") }
            // TensorFlow Lite's strided_slice StartForAxis / StopForAxis.
            var first = Int(begin[axis])
            if beginMask & (1 << axis) != 0 {
                first = step > 0 ? 0 : dim - 1
            } else {
                if first < 0 { first += dim }
                first = step > 0 ? min(max(first, 0), dim) : min(max(first, -1), dim - 1)
            }
            var stop = Int(end[axis])
            if shrink & (1 << axis) != 0 {
                stop = first + (step > 0 ? 1 : -1)
            } else if endMask & (1 << axis) != 0 {
                stop = step > 0 ? dim : -1
            } else {
                if stop < 0 { stop += dim }
                stop = step > 0 ? min(max(stop, 0), dim) : min(max(stop, -1), dim - 1)
            }
            let n = step > 0 ? max(0, (stop - first + step - 1) / step) : max(0, (first - stop - step - 1) / -step)
            start[pad + axis] = first
            stride[pad + axis] = step
            count[pad + axis] = n
        }
        guard count.reduce(1, *) == tensors[output].count else { throw LiteModel.Failure.malformed("slice size") }
    }
}

private struct ConvStep {
    var input: Int
    var output: Int
    var depthwise: Bool
    /// Input height, width, channels; output height, width, channels; kernel height, width.
    var inH: Int, inW: Int, inC: Int, outH: Int, outW: Int, outC: Int, kH: Int, kW: Int
    var strideH: Int, strideW: Int, dilationH: Int, dilationW: Int, padTop: Int, padLeft: Int
    var filter: [Int8]
    var bias: [Int32]
    var inputOffset: Int32
    var outputOffset: Int32
    var multipliers: [Int32]
    var shifts: [Int]
    var low: Int32, high: Int32

    init(_ op: Operator, tensors: [Tensor]) throws {
        depthwise = op.code == Builtin.depthwise
        input = op.inputs[0]
        output = op.outputs[0]
        let i = tensors[op.inputs[0]], f = tensors[op.inputs[1]], o = tensors[op.outputs[0]]
        guard i.shape.count == 4, f.shape.count == 4, o.shape.count == 4, i.shape[0] == 1,
              let weights = f.int8s, let inScale = i.scales.first, let outScale = o.scales.first else {
            throw LiteModel.Failure.unsupported("convolution shapes")
        }
        filter = weights
        (inH, inW, inC) = (i.shape[1], i.shape[2], i.shape[3])
        (outH, outW, outC) = (o.shape[1], o.shape[2], o.shape[3])
        (kH, kW) = (f.shape[1], f.shape[2])
        guard (depthwise ? f.shape[3] : f.shape[0]) == outC, depthwise || f.shape[3] == inC,
              !depthwise || outC % inC == 0 else {
            throw LiteModel.Failure.malformed("convolution filter")
        }
        let options = op.options
        let padding = try options?.int(0, size: 1, default: 0) ?? 0
        strideW = try options?.int(1, size: 4, default: 1) ?? 1
        strideH = try options?.int(2, size: 4, default: 1) ?? 1
        let activation: Int
        if depthwise {
            activation = try options?.int(4, size: 1, default: 0) ?? 0
            dilationW = try options?.int(5, size: 4, default: 1) ?? 1
            dilationH = try options?.int(6, size: 4, default: 1) ?? 1
        } else {
            activation = try options?.int(3, size: 1, default: 0) ?? 0
            dilationW = try options?.int(4, size: 4, default: 1) ?? 1
            dilationH = try options?.int(5, size: 4, default: 1) ?? 1
        }
        // TensorFlow Lite's ComputePaddingHeightWidth: SAME = 0, VALID = 1.
        func pad(_ size: Int, _ kernel: Int, _ stride: Int, _ dilation: Int, _ out: Int) -> Int {
            guard padding == 0 else { return 0 }
            let effective = (kernel - 1) * dilation + 1
            return max((out - 1) * stride + effective - size, 0) / 2
        }
        padTop = pad(inH, kH, strideH, dilationH, outH)
        padLeft = pad(inW, kW, strideW, dilationW, outW)
        bias = op.inputs.count > 2 && op.inputs[2] >= 0 ? (tensors[op.inputs[2]].int32s ?? []) : []
        if bias.isEmpty { bias = Array(repeating: 0, count: outC) }
        guard bias.count == outC else { throw LiteModel.Failure.malformed("bias") }
        inputOffset = -Int32(i.zeroPoints.first ?? 0)
        outputOffset = Int32(o.zeroPoints.first ?? 0)
        let scales = f.scales.count == outC ? f.scales : Array(repeating: f.scales.first ?? 0, count: outC)
        var multipliers: [Int32] = []
        var shifts: [Int] = []
        for scale in scales {
            let (m, s) = Quant.multiplier(Double(inScale) * Double(scale) / Double(outScale))
            multipliers.append(m)
            shifts.append(s)
        }
        self.multipliers = multipliers
        self.shifts = shifts
        (low, high) = try activationRange(activation, scale: outScale, zero: o.zeroPoints.first ?? 0)
    }
}

private struct FullyConnectedStep {
    var input: Int
    var output: Int
    var depth: Int
    var units: Int
    var batches: Int
    var filter: [Int8]
    var bias: [Int32]
    var inputOffset: Int32
    var filterOffset: Int32
    var outputOffset: Int32
    var multiplier: Int32
    var shift: Int
    var low: Int32, high: Int32

    init(_ op: Operator, tensors: [Tensor]) throws {
        input = op.inputs[0]
        output = op.outputs[0]
        let i = tensors[op.inputs[0]], f = tensors[op.inputs[1]], o = tensors[op.outputs[0]]
        guard f.shape.count == 2, let weights = f.int8s, let inScale = i.scales.first,
              let filterScale = f.scales.first, let outScale = o.scales.first, f.scales.count == 1 else {
            throw LiteModel.Failure.unsupported("fully connected shapes")
        }
        units = f.shape[0]
        depth = f.shape[1]
        guard depth > 0, i.count % depth == 0 else { throw LiteModel.Failure.malformed("fully connected input") }
        batches = i.count / depth
        filter = weights
        bias = op.inputs.count > 2 && op.inputs[2] >= 0 ? (tensors[op.inputs[2]].int32s ?? []) : []
        if bias.isEmpty { bias = Array(repeating: 0, count: units) }
        guard bias.count == units else { throw LiteModel.Failure.malformed("bias") }
        inputOffset = -Int32(i.zeroPoints.first ?? 0)
        filterOffset = -Int32(f.zeroPoints.first ?? 0)
        outputOffset = Int32(o.zeroPoints.first ?? 0)
        // GetQuantizedConvolutionMultipler: the product in double, then over the output's scale.
        (multiplier, shift) = Quant.multiplier(Double(inScale) * Double(filterScale) / Double(outScale))
        let activation = try op.options?.int(0, size: 1, default: 0) ?? 0
        (low, high) = try activationRange(activation, scale: outScale, zero: o.zeroPoints.first ?? 0)
    }
}

// MARK: - the arithmetic

/// gemmlowp's fixed point, as TensorFlow Lite's reference kernels use it.
enum Quant {
    /// `QuantizeMultiplier`: a real multiplier as a Q31 value and a power of two.
    static func multiplier(_ real: Double) -> (Int32, Int) {
        guard real != 0 else { return (0, 0) }
        let (fraction, exponent) = frexp(real)
        var shift = exponent
        var q = Int64((fraction * Double(Int64(1) << 31)).rounded())
        if q == Int64(1) << 31 {
            q /= 2
            shift += 1
        }
        if shift < -31 { return (0, 0) }
        if shift > 30 { return (Int32.max, 30) }
        return (Int32(q), shift)
    }

    /// `SaturatingRoundingDoublingHighMul`.
    @inline(__always)
    static func doublingHighMul(_ a: Int32, _ b: Int32) -> Int32 {
        if a == b && a == Int32.min { return Int32.max }
        let ab = Int64(a) * Int64(b)
        let nudge: Int64 = ab >= 0 ? (1 << 30) : (1 - (1 << 30))
        return Int32(truncatingIfNeeded: (ab + nudge) / (Int64(1) << 31))
    }

    /// `RoundingDivideByPOT`.
    @inline(__always)
    static func divideByPOT(_ x: Int32, _ exponent: Int) -> Int32 {
        guard exponent > 0 else { return x }
        let mask = (Int32(1) << exponent) - 1
        let remainder = x & mask
        let threshold = (mask >> 1) + (x < 0 ? 1 : 0)
        return (x >> exponent) + (remainder > threshold ? 1 : 0)
    }

    /// `MultiplyByQuantizedMultiplier` (double rounding, TensorFlow Lite's default).
    @inline(__always)
    static func multiply(_ x: Int32, _ multiplier: Int32, _ shift: Int) -> Int32 {
        let left = shift > 0 ? shift : 0
        let right = shift > 0 ? 0 : -shift
        return divideByPOT(doublingHighMul(x &* (Int32(1) << left), multiplier), right)
    }
}

private enum Kernels {
    static func conv(_ input: [Int8], _ c: ConvStep) -> [Int8] {
        var out = [Int8](repeating: 0, count: c.outH * c.outW * c.outC)
        let multiplier = c.outC / max(c.inC, 1)
        input.withUnsafeBufferPointer { inp in
            c.filter.withUnsafeBufferPointer { flt in
                out.withUnsafeMutableBufferPointer { dst in
                    for oy in 0..<c.outH {
                        for ox in 0..<c.outW {
                            for oc in 0..<c.outC {
                                var acc: Int32 = 0
                                for ky in 0..<c.kH {
                                    let iy = oy * c.strideH - c.padTop + ky * c.dilationH
                                    if iy < 0 || iy >= c.inH { continue }
                                    for kx in 0..<c.kW {
                                        let ix = ox * c.strideW - c.padLeft + kx * c.dilationW
                                        if ix < 0 || ix >= c.inW { continue }
                                        let base = (iy * c.inW + ix) * c.inC
                                        if c.depthwise {
                                            let ic = oc / multiplier
                                            acc &+= Int32(flt[(ky * c.kW + kx) * c.outC + oc])
                                                &* (Int32(inp[base + ic]) &+ c.inputOffset)
                                        } else {
                                            let fbase = ((oc * c.kH + ky) * c.kW + kx) * c.inC
                                            for ic in 0..<c.inC {
                                                acc &+= Int32(flt[fbase + ic]) &* (Int32(inp[base + ic]) &+ c.inputOffset)
                                            }
                                        }
                                    }
                                }
                                acc &+= c.bias[oc]
                                acc = Quant.multiply(acc, c.multipliers[oc], c.shifts[oc]) &+ c.outputOffset
                                dst[(oy * c.outW + ox) * c.outC + oc] = Int8(min(max(acc, c.low), c.high))
                            }
                        }
                    }
                }
            }
        }
        return out
    }

    static func fullyConnected(_ input: [Int8], _ f: FullyConnectedStep) -> [Int8] {
        var out = [Int8](repeating: 0, count: f.batches * f.units)
        for b in 0..<f.batches {
            for u in 0..<f.units {
                var acc: Int32 = 0
                for d in 0..<f.depth {
                    acc &+= (Int32(f.filter[u * f.depth + d]) &+ f.filterOffset)
                        &* (Int32(input[b * f.depth + d]) &+ f.inputOffset)
                }
                acc &+= f.bias[u]
                acc = Quant.multiply(acc, f.multiplier, f.shift) &+ f.outputOffset
                out[b * f.units + u] = Int8(min(max(acc, f.low), f.high))
            }
        }
        return out
    }

    static func slice(_ input: [Int8], _ s: SliceStep) -> [Int8] {
        var out: [Int8] = []
        out.reserveCapacity(s.count.reduce(1, *))
        let d = s.shape
        for a in 0..<s.count[0] {
            let i0 = s.start[0] + a * s.stride[0]
            for b in 0..<s.count[1] {
                let i1 = s.start[1] + b * s.stride[1]
                for c in 0..<s.count[2] {
                    let i2 = s.start[2] + c * s.stride[2]
                    for e in 0..<s.count[3] {
                        let i3 = s.start[3] + e * s.stride[3]
                        out.append(input[((i0 * d[1] + i1) * d[2] + i2) * d[3] + i3])
                    }
                }
            }
        }
        return out
    }

    /// TensorFlow Lite's `LUTPopulate` for the sigmoid.
    static func logisticTable(inScale: Float, inZero: Int, outScale: Float, outZero: Int,
                              low: Int, high: Int) -> [Int8] {
        let inverse = 1 / outScale
        return (-128...127).map { value in
            let dequantized = inScale * Float(value - inZero)
            let transformed = 1 / (1 + Float(exp(Double(-dequantized))))
            let quantized = Int((transformed * inverse).rounded()) + outZero
            return Int8(truncatingIfNeeded: min(max(quantized, low), high))
        }
    }
}

// MARK: - the flatbuffer

/// A FlatBuffers reader for the TensorFlow Lite schema, every read checked.
struct Flat {
    let bytes: [UInt8]

    init(_ bytes: [UInt8]) { self.bytes = bytes }

    private func check(_ at: Int, _ size: Int) throws {
        guard at >= 0, size >= 0, at <= bytes.count - size else { throw LiteModel.Failure.malformed("out of range") }
    }

    func u8(_ at: Int) throws -> UInt8 {
        try check(at, 1)
        return bytes[at]
    }

    func u16(_ at: Int) throws -> Int {
        try check(at, 2)
        return Int(bytes[at]) | Int(bytes[at + 1]) << 8
    }

    func u32(_ at: Int) throws -> UInt32 {
        try check(at, 4)
        return UInt32(bytes[at]) | UInt32(bytes[at + 1]) << 8 | UInt32(bytes[at + 2]) << 16 | UInt32(bytes[at + 3]) << 24
    }

    func u64(_ at: Int) throws -> UInt64 {
        UInt64(try u32(at)) | UInt64(try u32(at + 4)) << 32
    }

    func root() throws -> Table { Table(flat: self, at: Int(try u32(0))) }

    struct Table {
        let flat: Flat
        let at: Int

        /// Where field `index` is, nil when it is not there (its default).
        func field(_ index: Int) throws -> Int? {
            let vtable = at - Int(Int32(bitPattern: try flat.u32(at)))
            let size = try flat.u16(vtable)
            let slot = 4 + 2 * index
            guard slot + 2 <= size else { return nil }
            let offset = try flat.u16(vtable + slot)
            return offset == 0 ? nil : at + offset
        }

        /// A scalar of `size` bytes (signed for 4, unsigned for 1).
        func int(_ index: Int, size: Int, default value: Int) throws -> Int {
            guard let p = try field(index) else { return value }
            switch size {
            case 1: return Int(try flat.u8(p))
            default: return Int(Int32(bitPattern: try flat.u32(p)))
            }
        }

        func table(_ index: Int) throws -> Table? {
            guard let p = try field(index) else { return nil }
            return Table(flat: flat, at: p + Int(try flat.u32(p)))
        }

        /// The start and length of vector field `index`.
        private func vector(_ index: Int, element: Int) throws -> (Int, Int)? {
            guard let p = try field(index) else { return nil }
            let v = p + Int(try flat.u32(p))
            let count = Int(try flat.u32(v))
            try flat.check(v + 4, count * element)
            return (v + 4, count)
        }

        func tables(_ index: Int) throws -> [Table] {
            guard let (start, count) = try vector(index, element: 4) else { return [] }
            return try (0..<count).map { i in
                let e = start + 4 * i
                return Table(flat: flat, at: e + Int(try flat.u32(e)))
            }
        }

        func ints(_ index: Int) throws -> [Int] {
            guard let (start, count) = try vector(index, element: 4) else { return [] }
            return try (0..<count).map { Int(Int32(bitPattern: try flat.u32(start + 4 * $0))) }
        }

        func longs(_ index: Int) throws -> [Int] {
            guard let (start, count) = try vector(index, element: 8) else { return [] }
            return try (0..<count).map { Int(Int64(bitPattern: try flat.u64(start + 8 * $0))) }
        }

        func floats(_ index: Int) throws -> [Float] {
            guard let (start, count) = try vector(index, element: 4) else { return [] }
            return try (0..<count).map { Float(bitPattern: try flat.u32(start + 4 * $0)) }
        }

        func bytes(_ index: Int) throws -> [UInt8] {
            guard let (start, count) = try vector(index, element: 1) else { return [] }
            return Array(flat.bytes[start..<(start + count)])
        }

        func string(_ index: Int) throws -> String? {
            guard try field(index) != nil else { return nil }
            return String(decoding: try bytes(index), as: UTF8.self)
        }
    }
}
