import os
import time
import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer
from huggingface_hub import hf_hub_download

REPO_ID = "Xenova/bert-base-multilingual-uncased-sentiment"
MODEL_FILENAME = "onnx/model_quantized.onnx"
TOKENIZER_FILENAME = "tokenizer.json"


class AnalizadorSentimientoONNX:
    def _asegurar_archivos(self):
        tok_path = os.path.join(self.cache_dir, TOKENIZER_FILENAME)
        mod_path = os.path.join(self.cache_dir, MODEL_FILENAME)
        if not os.path.exists(tok_path):
            print(f"[NLP] Descargando '{TOKENIZER_FILENAME}'...")
            tok_path = hf_hub_download(repo_id=REPO_ID, filename=TOKENIZER_FILENAME, local_dir=self.cache_dir)
        if not os.path.exists(mod_path):
            print(f"[NLP] Descargando '{MODEL_FILENAME}'...")
            mod_path = hf_hub_download(repo_id=REPO_ID, filename=MODEL_FILENAME, local_dir=self.cache_dir)
        return tok_path, mod_path

    def __init__(self, cache_dir=None):
        self.cache_dir = cache_dir or os.getenv("MODEL_DIR", "./models_cache")
        os.makedirs(self.cache_dir, exist_ok=True)
        tok_path, mod_path = self._asegurar_archivos()

        print(f"[NLP] Cargando modelo desde '{self.cache_dir}'...")
        self.tokenizer = Tokenizer.from_file(tok_path)
        self.tokenizer.enable_truncation(max_length=512)

        opciones = ort.SessionOptions()
        opciones.intra_op_num_threads = 2
        opciones.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            mod_path, sess_options=opciones, providers=["CPUExecutionProvider"]
        )
        self.input_names = [inp.name for inp in self.session.get_inputs()]
        print(f"[NLP] Modelo listo. Entradas: {self.input_names}")

    def predecir_estrellas(self, texto: str) -> int:
        encoded = self.tokenizer.encode(texto)
        posibles = {
            "input_ids": np.array([encoded.ids], dtype=np.int64),
            "attention_mask": np.array([encoded.attention_mask], dtype=np.int64),
            "token_type_ids": np.array([encoded.type_ids], dtype=np.int64),
        }
        entradas = {k: posibles[k] for k in self.input_names if k in posibles}
        logits = self.session.run(None, entradas)[0][0]
        return int(np.argmax(logits)) + 1

if __name__ == "__main__":
    t0 = time.time()
    analizador = AnalizadorSentimientoONNX()
    print(f"Tiempo de carga: {time.time() - t0:.2f} s\n")

    resenas = [
        "Pesimo producto, llego roto y nadie contesta.",
        "No me convence mucho, la bateria dura poco.",
        "Esta bien, cumple su funcion sin destacar.",
        "Buena calidad y envio rapido, muy contento.",
        "Espectacular, supera todas mis expectativas!",
    ]

    notas = []
    t1 = time.time()
    for i, texto in enumerate(resenas, start=1):
        nota = analizador.predecir_estrellas(texto)
        notas.append(nota)
        print(f"Resena {i} -> {nota} estrellas | {texto}")

    print(f"\nResultado (lista de enteros): {notas}")
    print(f"Tiempo total inferencia: {time.time() - t1:.2f} s")
