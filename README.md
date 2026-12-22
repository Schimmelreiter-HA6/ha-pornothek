# Pornothek für Home Assistant

Wunschlisten, Warenkörbe, Bestellungen und gekaufte Titel aus Erotik-Filmshops in Home Assistant –
mit eigener Dashboard-Karte, die zu jedem Titel die Cover zeigt.

Unterstützt: **xjuggler.de**, **jeedoo.com**, **OpenErotik** (shop.openerotik.com und shop.openerotik.de
mit einem Konto; beide Adressen haben eigene Wunschlisten und Warenkörbe, die Bestellungen sind gemeinsam)
und **Dorcel Vision** (gekaufte Streams/Downloads und Favoriten, siehe unten).

Jeder Shop hat seinen eigenen Katalog (xjuggler und jeedoo vergeben dieselben Nummern teils an
verschiedene Artikel). Titel verschiedener Shops werden zu **einer** Karte zusammengelegt, wenn Titel und Label
übereinstimmen (Groß-/Kleinschreibung, Satzzeichen und Umlaute egal; beim Label zählt der Teil vor „ - “,
also „Tabu - Pornoklassiker“ = „Tabu“).

## Was gespeichert wird

Alles liegt in einer SQLite-Datenbank unter `/config/pornothek/pornothek.db`, die Bilder unter
`/config/pornothek/covers/<produkt-id>/<n>.jpg`:

- **Warenkorb** je Shop: Menge und Preis.
- **Wunschliste** je Konto und Shop: Datum, Preise neu/gebraucht, günstigstes Angebot, Wunschpreis,
  „günstiger um“, Sale, „schon bestellt am“.
- **Bestellungen** je Artikel: Bestellnummer und -datum, Preis, Zustand, Verkäufer, Status,
  Versanddatum, Versanddienst, Sendungsnummer mit Link, Rechnung. OpenErotik zeigt in Bestellungen keinen
  Artikel-Link; die Artikel werden per Shop-Suche zugeordnet (nur exakte Treffer). Was nicht gefunden wird,
  bekommt eine Karte ohne Cover.
- **Titeldaten** von der Produktseite: Label, Format, Darsteller, Regie, Laufzeit, Erscheinungsdatum,
  Sprache, Genre, EAN, Beschreibung.
- **Alle Bilder** jedes Titels in der größten Fassung, die der Shop liefert – bei xjuggler/jeedoo längste Seite
  800 px (Vorder- und Rückseite, teils Szenenbilder oder DVD-Rücken), bei OpenErotik 750 × 500 px.

Produktseiten und Bilder werden nach jedem Abruf im Hintergrund nachgeladen, mit Pausen zwischen den
Anfragen. Beim ersten Mal dauert das bei 1.500 Titeln eine Weile; die Karte zeigt bis dahin
„Cover wird noch geladen“.

## Einrichtung

1. Ordner `custom_components/pornothek` nach `/config/custom_components/` kopieren und Home Assistant neu starten.
2. *Einstellungen → Geräte & Dienste → Integration hinzufügen → Pornothek*.
   Seite wählen, dann Benutzername (bei OpenErotik die E-Mail-Adresse) und Passwort eingeben, bei Dorcel Vision
   den Cookie-Export (siehe unten). Für jedes Konto einmal hinzufügen.
3. Karte ins Dashboard:

   ```yaml
   type: custom:pornothek-karten
   ```

   Die Integration liefert die Karte selbst aus; eine Ressource muss nicht eingetragen werden.
   Optionen: `status: wunschliste|bestellt|gekauft` (Vorauswahl), `sort: date|name|price_asc|price_desc|cheaper`,
   `status: warenkorb` und `status: doppelt` sind ebenfalls möglich; `page_size` (Karten je Nachladen, Standard 40), `image_height` (Bildhöhe in px, Standard 360).

### Dorcel Vision

Die Anmeldeseite von Dorcel Vision liegt hinter Cloudflare. Statt Benutzername und Passwort nimmt die
Integration deshalb die Cookies eines Browsers, in dem man angemeldet ist: Cookies von
`www.account-dorcel.com` mit einer Cookie-Erweiterung als JSON exportieren und beim Einrichten einfügen.
Gebraucht wird nur das Cookie `rm` („angemeldet bleiben“, gilt etwa ein Jahr); damit holt sich die
Integration über die zentrale Anmeldung von Dorcel selbst eine neue Sitzung. Läuft es ab, fragt Home
Assistant nach einem neuen Export.

- **Gekauft** sind alle Filme der Download-Liste. Dorcel nennt dort weder Kaufdatum noch Preis.
- **Wunschliste** sind die Favoriten; „Auf die Wunschliste“ und „Entfernen“ schalten den Favoriten um.
- Zu jedem Film werden auch der englische und der französische Titel gemerkt (aus den Adressen der
  Sprachfassungen), damit lokale Ordner unter dem Originaltitel gefunden werden – etwa „Club Libertin 045“
  für „Swinger-Club Vol.45“.
- Dorcel sperrt eine Adresse für eine Weile, die zu schnell hintereinander fragt. Die Integration wartet
  deshalb 4 Sekunden zwischen zwei Abrufen; die erste Runde mit Produktseiten und Covern dauert bei
  100 Filmen gut eine Viertelstunde.

**Optionen der Integration:** Abruf alle … Stunden (Standard 6) und wie viele Tage nach dem Versand ein
Artikel noch als „bestellt“ zählt (Standard 14), danach als „gekauft“.

## Karte

- Filter **Alle / Wunschliste / Warenkorb / Bestellt / Gekauft / Doppelt**, für die Wunschliste zusätzlich
  **Zu haben / Günstiger / Ohne Angebot**, dazu Shop, Suche (Titel, Label, Darsteller, Regie) und Sortierung.
- Jede Karte: Cover mit Blättern (Pfeile, Wischen, Zähler), Titel, Label · Format, Darsteller, Preis,
  Kennzeichen für Wunschliste, Warenkorb, Preisnachlass, Sale, Versand und Kauf – jeweils mit Shop.
- Klick öffnet das Detailfenster: Bild bis 70 % der Fensterhöhe, alle Angaben, Wunschlisten-Einträge,
  Warenkorb, Bestellungen mit Sendungsverfolgung und Rechnung, Links zu allen Shops.
  Klick aufs Bild zeigt es im Vollbild; ← → blättern, Esc schließt.

## Doppelkäufe vermeiden

**Doppelt** zeigt alle Titel, die schon gekauft oder bestellt sind und trotzdem noch auf einer Wunschliste oder
in einem Warenkorb stehen – auch über Shop-Grenzen hinweg (gekauft bei jeedoo, gemerkt bei xjuggler).
Ein Knopf „♥ entfernen · <Shop>“ auf der Karte und im Detailfenster nimmt den Titel nach einer Rückfrage von der
Wunschliste des Shops (xjuggler, jeedoo, OpenErotik.com und .de; nur für Admins). Erst wenn der Shop das Entfernen bestätigt, verschwindet der Eintrag auch in Home Assistant.

## Eigene Sammlung

Die Integration liest die eigene Filmsammlung von einer in Home Assistant eingebundenen Freigabe
(`/media/Pornos/Genres`, eingebunden als Netzwerkspeicher für Medien; nur Lesen nötig). Der
Genre-Ordner `Zoophilia` und die Versionsordner `$SBV$` von SyncBack Pro werden nie gelesen. Was ein Eintrag ist, ergibt sich aus den Ordnern darüber:

| Art | Eintrag |
|---|---|
| Filme | ein Ordner mit Videodateien direkt in einem `Filme`-Ordner, oder eine Ebene tiefer als Folge einer Serie (`Filme/Teeny-Exzesse/<Folge>`); bei `GGG - 666 - JT - SexBox` direkt im Genre. Ein Ordner mit „Split Scenes“ im Namen ist ein Film, auch wenn seine Szenen in Unterordnern liegen; ebenso eine kopierte DVD/Blu-ray (`VIDEO_TS`/`BDMV`), deren Hauptfilm für die Bewertung zählt |
| Clips | alle anderen Ordner mit Videodateien, z. B. unter `Clips`, `Sites` oder `unsortiert`, Szenen-Varianten im Ordner einer Darstellerin, und jeder Ordner mit fünf oder mehr einzelnen Videos |
| Bilder | jeder Ordner mit Bildern unterhalb eines `Bilder`-Ordners |
| Magazine | jeder Ordner mit Seiten-Scans und jede PDF-/Comic-Datei unterhalb von `eBooks`, `Magazine` oder `Comics` |

Die Sammlung wird drei Minuten nach dem Start und dann einmal täglich eingelesen, auf Wunsch sofort
mit der Aktion `pornothek.scan_collection`.

Ist in MediaWizz die Verbindung über MQTT eingerichtet und in Home Assistant die MQTT-Integration, meldet MediaWizz
jeden Ordner, der neu ist, sich ändert, umbenannt wird oder verschwindet. Die Integration liest dann nur diese Ordner
(nach einer Minute, bei laufenden Meldungen höchstens alle zehn Minuten), und die ganze Sammlung nur noch einmal pro Woche statt täglich. Administratoren
haben dann im Detaildialog den Knopf „Fehlerprüfung“: MediaWizz nimmt sich diesen Film als Nächstes vor. Beides
setzt voraus, dass der überwachte Ordner in MediaWizz derselbe ist wie die eingebundene Sammlung und das erste
Topic-Stück `mediawizz` heißt.

Für die Bewertung vermisst [MediaWizz](https://github.com/Schimmelreiter/mediawizz) auf dem Dateiserver die Videos und legt
in jeden Ordner eine versteckte `.movie.yaml` mit den technischen Daten und, nach der vollständigen Prüfung, den
Dekodierfehlern. Wo sie noch fehlt oder nicht zur Datei passt, zählt die `<Datei>.pornothek.json` des älteren Skripts
[`tools/Pornothek-Pruefung.ps1`](tools/Pornothek-Pruefung.ps1).

| Bewertung | Bedeutung |
|---|---|
| gut | lesbar, fehlerfrei, Video-Bitrate über der Grenze seines Codecs |
| schwach | als (LQ)/(TV-Rip) markiert oder Bitrate zu niedrig – der Titel bleibt kaufenswert |
| defekt | nicht lesbar oder Dekodierfehler – zählt nicht |
| ungeprüft | noch keine Auswertung vorhanden |

KI-Hochskalierungen zählen nicht, wenn die Quelle daneben liegt. Im Detaildialog lässt sich die
Bewertung je Film überschreiben („Fassung genügt“ / „Bessere Fassung gesucht“); das gilt, bis sich
die Videodateien ändern.

Filme werden Shop-Titeln zugeordnet, wenn alle Wörter des Ordnernamens im Shop-Titel stehen und
der Shop-Titel nur Label- oder Füllwörter hinzufügt („Color Climax Bestsellers Video 236“ =
„Bestsellers 236“). Zugeordnet werden nur Filme und Magazine, nicht aus `Sites`. Liegt ein Titel lokal in guter
Qualität vor und steht er noch auf einer Wunschliste oder im Warenkorb, gilt er als doppelt.
Magazine zählen ohne Bewertung als vorhanden. Als Bilder zeigt die Karte ihre ersten beiden Seiten: bei Scan-Ordnern die Dateien mit den niedrigsten Seitennummern, bei PDF, EPUB und CBZ die ersten beiden Seiten der Datei (gerendert beim Anzeigen, zwischengespeichert in `/tmp`). Die Karte zeigt mit `status: lokal` die Sammlung nach
Art (mehrere gleichzeitig wählbar), Genre und Bewertung; optional `kinds: [film, clip, bilder, magazin]`
und `genre: <Ordner>` als Vorbelegung. Zusätzlich lässt sich nach „Mit Cover“ / „Ohne Cover“ filtern; es zählen Bilddateien im Ordner (`cover: with|without`), nicht Bilder aus einem Shop.

### Ordner öffnen

Im Detaildialog steht bei jedem lokalen Eintrag der Pfad ohne Laufwerksbuchstaben
(`\Dateien\Porn\Genres\…`), mit Knopf zum Kopieren. Der Pfad ist zugleich ein Link
`pornothek://open/…`. Damit er den Ordner im Explorer öffnet, auf jedem Windows-PC einmal
[`tools/Install-PornothekProtocol.ps1`](tools/Install-PornothekProtocol.ps1) ausführen (ohne Adminrechte;
`-Uninstall` entfernt es wieder). Der Handler nimmt das erste Laufwerk, auf dem der Pfad existiert
(E: auf dem Dateiserver, S: auf den anderen PCs; anpassbar in `pornothek-open.ps1`), und öffnet nur
Pfade unterhalb von `\Dateien\Porn\`.

### In den Shops suchen und Cover holen

Im Detaildialog sucht „In den Shops suchen“ den Titel gleichzeitig bei xjuggler, jeedoo und
OpenErotik (Suchbegriff änderbar) und zeigt die Treffer mit Bild, Preis und ob sie schon auf
Wunschliste, im Warenkorb oder gekauft sind – etwa um eine bessere Fassung zu finden.
Admins setzen einen Treffer mit „♥ Auf die Wunschliste“ direkt auf die Wunschliste des Shops
(bei xjuggler mit dem aktuellen Bestpreis als Wunschpreis).
Fehlen einem Film die Cover, holt „Cover aus Shop holen“ sie vom gewählten Treffer in den
Filmordner (nur Admins): von xjuggler und jeedoo `<Titel> - Cover 1 - Front.jpg` und
`<Titel> - Cover 2 - Back.jpg`, von OpenErotik das ganze Cover als `<Titel> - Covers.jpg`
(mit Shop-Wasserzeichen). Gibt es die Seite schon (`… - Cover 1 - Front.jpg` usw., auch unter anderem Titel), stehen
Shop-Bild und vorhandenes Bild nebeneinander, und man wählt, welches bleibt; ohne diese Wahl wird nichts überschrieben. Dafür muss die Freigabe
beschreibbar eingebunden sein.

## Sensoren und Ereignis

Je Konto: *Wunschliste*, *Wunschliste verfügbar*, *Wunschliste günstiger*, *Warenkorb*, *Bestellt*, *Gekaufte Titel*
und (abgeschaltet) *Cover ausstehend*.

Ereignis `pornothek_wunschliste` bei Änderungen auf der Wunschliste (nicht beim allerersten Abruf):

| `kind` | Bedeutung |
|---|---|
| `verfuegbar` | Titel hat wieder ein Angebot |
| `guenstiger` | günstigstes Angebot ist gesunken (`before` → `price`) |
| `neu` | Titel neu auf der Wunschliste |

Weitere Felder: `id` (Karte), `key` (Titel), `name`, `label`, `medium`, `price`, `site`, `shop`, `account`.

```yaml
triggers:
  - trigger: event
    event_type: pornothek_wunschliste
    event_data:
      kind: verfuegbar
actions:
  - action: notify.telegram
    data:
      message: "{{ trigger.event.data.name }} gibt es wieder ab {{ trigger.event.data.price }} € ({{ trigger.event.data.shop }})"
```
