// Calendário da Apple pelo EventKit. Uso: calendario calendars | calendario apply < ops.json
//
// Binário à parte do dos Reminders de propósito: o acesso que o macOS dá fica
// preso ao binário, e recompilar o dos Reminders para lhe juntar o calendário
// podia custar o acesso que ele já tem.
//
// ops = {"upsert": [{ref, uid?, calendar, title, notes, date, start?, end?}],
//        "delete": [uid]}
// Sem `start` o evento é de dia inteiro. Um `uid` que já não existe, ou nenhum,
// procura primeiro um evento com o mesmo título à mesma hora em qualquer
// calendário (o que o Cristopher importou da Apple, ou o que a exportação antiga
// por AppleScript lá deixou) e só cria se não houver nenhum.
import EventKit
import Foundation

func morre(_ msg: String, _ codigo: Int32 = 1) -> Never {
    let saida = ["ok": false, "error": msg] as [String: Any]
    if let d = try? JSONSerialization.data(withJSONObject: saida) {
        FileHandle.standardOutput.write(d)
    }
    exit(codigo)
}

func escreve(_ obj: [String: Any]) {
    guard let d = try? JSONSerialization.data(withJSONObject: obj) else { morre("json") }
    FileHandle.standardOutput.write(d)
}

let store = EKEventStore()

func pedeAcesso() {
    let sem = DispatchSemaphore(value: 0)
    var concedido = false
    var erro: Error?
    store.requestFullAccessToEvents { ok, e in
        concedido = ok
        erro = e
        sem.signal()
    }
    // Com a pergunta no ecrã e ninguém a responder, desiste antes do tecto do
    // agente: morto por ele, o filho relançado ficava para trás à espera.
    if sem.wait(timeout: .now() + 90) == .timedOut {
        morre("à espera que autorizes o Calendário no ecrã do Mac", 2)
    }
    if !concedido {
        morre("sem acesso ao Calendário\(erro.map { ": \($0.localizedDescription)" } ?? "")", 2)
    }
}

let local: DateFormatter = {
    let f = DateFormatter()
    f.dateFormat = "yyyy-MM-dd HH:mm"
    f.locale = Locale(identifier: "en_US_POSIX")
    f.timeZone = TimeZone.current
    return f
}()

func inicioEFim(_ o: [String: Any]) -> (Date, Date, Bool)? {
    guard let dia = o["date"] as? String,
          let meiaNoite = local.date(from: "\(dia) 00:00") else { return nil }
    guard let s = o["start"] as? String, !s.isEmpty, let ini = local.date(from: "\(dia) \(s)") else {
        return (meiaNoite, Calendar.current.date(byAdding: .day, value: 1, to: meiaNoite)!, true)
    }
    var fim = ini.addingTimeInterval(30 * 60)
    if let e = o["end"] as? String, !e.isEmpty, let f = local.date(from: "\(dia) \(e)") {
        // Um bloco que passa da meia-noite (23:30–00:40) acaba no dia seguinte.
        fim = f > ini ? f : Calendar.current.date(byAdding: .day, value: 1, to: f)!
    }
    return (ini, fim, false)
}

func calendarios() {
    let cals = store.calendars(for: .event).map { c -> [String: Any] in
        ["id": c.calendarIdentifier, "name": c.title, "writable": c.allowsContentModifications,
         "source": c.source?.title ?? ""]
    }
    escreve(["ok": true, "calendars": cals])
}

func apply() {
    guard let entrada = try? FileHandle.standardInput.readToEnd(),
          let ops = try? JSONSerialization.jsonObject(with: entrada) as? [String: Any] else {
        morre("stdin não é json")
    }
    let escreviveis = store.calendars(for: .event).filter { $0.allowsContentModifications }
    func calendario(_ nome: String?) -> EKCalendar? {
        escreviveis.first { $0.title == nome } ?? store.defaultCalendarForNewEvents
    }

    var resultado: [String: Any] = [:]
    var gravados: [(String, EKEvent, String)] = []
    for o in ops["upsert"] as? [[String: Any]] ?? [] {
        let ref = o["ref"] as? String ?? ""
        guard let (ini, fim, diaInteiro) = inicioEFim(o) else {
            resultado[ref] = ["status": "error", "error": "data inválida"]
            continue
        }
        let titulo = (o["title"] as? String ?? "").trimmingCharacters(in: .whitespaces)
        var ev: EKEvent?
        var estado = "updated"
        if let uid = o["uid"] as? String, !uid.isEmpty {
            ev = store.calendarItem(withIdentifier: uid) as? EKEvent
        }
        if ev == nil {
            // Procura também o dia antes e o depois: um evento de dia inteiro
            // começa à meia-noite e o predicado da Apple é por sobreposição.
            let pred = store.predicateForEvents(withStart: ini.addingTimeInterval(-60), end: fim.addingTimeInterval(60), calendars: nil)
            ev = store.events(matching: pred).first {
                ($0.title ?? "").trimmingCharacters(in: .whitespaces) == titulo
                    && $0.isAllDay == diaInteiro
                    && (diaInteiro ? Calendar.current.isDate($0.startDate, inSameDayAs: ini) : abs($0.startDate.timeIntervalSince(ini)) < 60)
            }
            estado = ev == nil ? "created" : "adopted"
        }
        if let e = ev, !e.calendar.allowsContentModifications {
            // Feriados, aniversários, subscrições: lêem-se, não se escrevem.
            resultado[ref] = ["status": "readonly", "uid": e.calendarItemIdentifier]
            continue
        }
        if let e = ev, estado == "adopted" {
            // Já lá estava: liga-se e não se mexe — é o original, e o que o
            // Cristopher tem dele pode ser menos (a importação não trazia notas).
            resultado[ref] = ["status": estado, "uid": e.calendarItemIdentifier]
            continue
        }
        let e = ev ?? EKEvent(eventStore: store)
        if ev == nil {
            guard let cal = calendario(o["calendar"] as? String) else {
                resultado[ref] = ["status": "error", "error": "sem calendário onde escrever"]
                continue
            }
            e.calendar = cal
        }
        e.title = titulo
        let notas = o["notes"] as? String ?? ""
        e.notes = notas.isEmpty ? nil : notas
        e.isAllDay = diaInteiro
        e.startDate = ini
        e.endDate = fim
        do {
            try store.save(e, span: .thisEvent, commit: false)
            gravados.append((ref, e, estado))
        } catch {
            resultado[ref] = ["status": "error", "error": error.localizedDescription]
        }
    }

    var apagados: [String] = []
    for uid in ops["delete"] as? [String] ?? [] {
        guard let e = store.calendarItem(withIdentifier: uid) as? EKEvent else {
            apagados.append(uid)                    // já não existe: está feito
            continue
        }
        if !e.calendar.allowsContentModifications { apagados.append(uid); continue }
        do {
            try store.remove(e, span: .thisEvent, commit: false)
            apagados.append(uid)
        } catch {}
    }

    do { try store.commit() } catch { morre("commit falhou: \(error.localizedDescription)") }
    // O id de um evento novo só é certo depois do commit.
    for (ref, e, estado) in gravados {
        resultado[ref] = ["status": estado, "uid": e.calendarItemIdentifier]
    }
    escreve(["ok": true, "results": resultado, "deleted": apagados])
}

// Corrido pelo agente, o macOS atribui o pedido de acesso ao Python que o lançou
// (sem Info.plist, por isso recusado sem perguntar). Relança-se a si próprio a
// dizer que responde por si — é o Info.plist deste binário que o macOS lê.
func respondePorSi() {
    if ProcessInfo.processInfo.environment["CALENDARIO_PROPRIO"] == "1" { return }
    typealias Disclaim = @convention(c) (UnsafeMutablePointer<posix_spawnattr_t?>, Int32) -> Int32
    guard let h = dlopen(nil, RTLD_NOW), let f = dlsym(h, "responsibility_spawnattrs_setdisclaim") else { return }
    var attr: posix_spawnattr_t?
    posix_spawnattr_init(&attr)
    _ = unsafeBitCast(f, to: Disclaim.self)(&attr, 1)
    var env = ProcessInfo.processInfo.environment
    env["CALENDARIO_PROPRIO"] = "1"
    let caminho = Bundle.main.executablePath ?? CommandLine.arguments[0]
    let argv = ([caminho] + CommandLine.arguments.dropFirst()).map { strdup($0) } + [nil]
    let envp = env.map { strdup("\($0.key)=\($0.value)") } + [nil]
    var pid: pid_t = 0
    guard posix_spawn(&pid, caminho, nil, &attr, argv, envp) == 0 else { return }
    var estado: Int32 = 0
    waitpid(pid, &estado, 0)
    exit((estado >> 8) & 0xff)
}

respondePorSi()
pedeAcesso()
let comando = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "calendars"
switch comando {
case "calendars": calendarios()
case "apply": apply()
default: morre("comando desconhecido: \(comando)")
}
