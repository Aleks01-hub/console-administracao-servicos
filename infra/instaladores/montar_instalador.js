// Gera instalar_sprint3.sh a partir de instalador.modelo.sh, embutindo os arquivos e o token do agente.
// Uso (Windows):  node montar_instalador.js
const fs = require("fs"), path = require("path");
const dir = __dirname;
let s = fs.readFileSync(path.join(dir, "instalador.modelo.sh"), "utf8");
s = s.replace(/^@@ARQUIVO:(.+)@@$/gm, (_, rel) => {
  const corpo = fs.readFileSync(path.join(dir, rel), "utf8");
  if (corpo.includes("__FIM_ARQUIVO__")) throw new Error("marcador dentro de " + rel);
  return `cat > "$SRC/${rel}" <<'__FIM_ARQUIVO__'\n${corpo.replace(/\n?$/, "\n")}__FIM_ARQUIVO__`;
});
const token = fs.readFileSync(path.join(dir, "agente-vbox", "token.key"), "utf8").trim();
if (!/^[0-9a-f]{48}$/.test(token)) throw new Error("token inválido");
s = s.replace("@@TOKEN@@", token);
fs.writeFileSync(path.join(dir, "instalar_sprint3.sh"), s.replace(/\r\n/g, "\n"));
console.log("instalar_sprint3.sh gerado:", s.split("\n").length, "linhas");
