sudo apt-get install -y -qq nasm binutils make
make train
curl -fsSL "$TINY_SHAKESPEARE_URL" -o data/tinyshakespeare.txt

./build/asm-gpt-train --data data/tinyshakespeare.txt --steps 400 --lr 0.002 --wd 0.15 --warmup 40 -t 4 --eval-every 40 --sample-every 100 --save checkpoints/demo.ckpt
./build/asm-gpt-train --load checkpoints/demo.ckpt --sample-only --prompt "JULIET:\n" --sample-tokens 240 --temp 0.75 --seed 7 -t 4
./build/asm-gpt-train --load checkpoints/demo.ckpt --sample-only --prompt "KING RICHARD:\n" --sample-tokens 240 --temp 0.3 --seed 7 -t 4
./build/asm-gpt-train --load checkpoints/demo.ckpt --sample-only --prompt "KING RICHARD:\n" --sample-tokens 240 --temp 1.3 --seed 7 -t 4

sudo apt-get install -y -qq python3-venv
python3 -m venv .venv 
source .venv/bin/activate
pip install -q numpy huggingface_hub
export HF_HUB_DISABLE_TELEMETRY=1
mkdir -p models
hf download Qwen/Qwen3-0.6B config.json model.safetensors tokenizer.json --local-dir models/qwen3-0.6b-bf16
python3 scripts/export_weights.py --model-dir models/qwen3-0.6b-bf16 --out models/qwen3-0.6b-q8_0.asmbin --scale-dtype fp16
make inference

./build/asm-llm -m models/qwen3-0.6b-q8_0.asmbin -p "Explain how a CPU cache works in 3 concise sentences." -n 128 -t 4
./build/asm-llm -m models/qwen3-0.6b-q8_0.asmbin -p "Write a Python function that checks if a number is prime." -n 200 -t 4
./build/asm-llm -m models/qwen3-0.6b-q8_0.asmbin -p "Write a one-sentence motto for a systems programmer." -n 64 -t 4 --temp 0.6 --topp 0.95 --seed 1337
./build/asm-llm -m models/qwen3-0.6b-q8_0.asmbin --chat -t 4
