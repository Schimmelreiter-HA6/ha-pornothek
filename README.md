# Pornothek für Home Assistant

Wunschlisten, Warenkörbe, Bestellungen und gekaufte Titel aus Erotik-Filmshops in Home Assistant –
mit eigener Dashboard-Karte, die zu jedem Titel die Cover zeigt.

Unterstützt: **xjuggler.de**, **jeedoo.com** und **OpenErotik** (shop.openerotik.com und shop.openerotik.de
mit einem Konto; beide Adressen haben eigene Wunschlisten und Warenkörbe, die Bestellungen sind gemeinsam).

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
   Seite wählen, Benutzername (bei OpenErotik die E-Mail-Adresse) und Passwort eingeben. Für jedes Konto einmal hinzufügen.
3. Karte ins Dashboard:

   ```yaml
   type: custom:pornothek-karten
   ```

   Die Integration liefert die Karte selbst aus; eine Ressource muss nicht eingetragen werden.
   Optionen: `status: wunschliste|bestellt|gekauft` (Vorauswahl), `sort: date|name|price_asc|price_desc|cheaper`,
   `status: warenkorb` und `status: doppelt` sind ebenfalls möglich; `page_size` (Karten je Nachladen, Standard 40), `image_height` (Bildhöhe in px, Standard 360).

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
Wunschliste des Shops (xjuggler, jeedoo, OpenErotik.com; nur für Admins). Für OpenErotik.de gibt es einen Link
zur Wunschliste dort. Erst wenn der Shop das Entfernen bestätigt, verschwindet der Eintrag auch in Home Assistant.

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
