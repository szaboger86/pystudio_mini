# Markdown előnézet – teszt

Ez egy **félkövér**, egy *dőlt* és egy ~~áthúzott~~ szöveg, valamint `inline kód`.

## Lista

- első elem
- második elem
    - beágyazott elem

1. számozott
2. lista

## Kódblokk

```python
def udvozles(nev: str) -> str:
    """Egy rövid példa függvény."""
    return f"Szia, {nev}!"


print(udvozles("Gergely"))
```

## Idézet

> A jó eszköz az, amelyiket észre sem veszed használat közben.

## Táblázat

| Funkció       | Állapot | Megjegyzés                   |
|---------------|:-------:|------------------------------|
| Markdown      |   ✔     | `markdown` csomag            |
| HTML          |   ✔     | QtWebEngine (Chromium)       |
| Élő frissítés |   ✔     | gépelés közben, ~0,35 s után |

## Linkek

- [teszt.html](teszt.html) – helyi fájl: az IDE-ben nyílik meg
- [Python dokumentáció](https://docs.python.org/3/) – a böngészőben nyílik

---

*Írd át ezt a fájlt, és nézd, ahogy jobbra azonnal frissül.*
