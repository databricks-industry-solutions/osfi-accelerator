"""MLflow models-from-code entry: inference uses only the logged fine-tuned weights."""

import mlflow


class LocalLanguageModel(mlflow.pyfunc.PythonModel):
    def load_context(self, context):
        from transformers import AutoModelForCausalLM, AutoTokenizer

        path = context.artifacts["weights"]
        self.tokenizer = AutoTokenizer.from_pretrained(
            path, local_files_only=True, trust_remote_code=False
        )
        self.model = AutoModelForCausalLM.from_pretrained(
            path, local_files_only=True, trust_remote_code=False
        ).to("cpu")
        self.model.eval()

    def predict(self, context, model_input, params=None):
        import torch

        results = []
        for prompt in model_input["prompt"].tolist():
            if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 4000:
                raise ValueError("prompt must contain 1–4000 characters")
            encoded = self.tokenizer(prompt, return_tensors="pt", truncation=True, max_length=256)
            with torch.inference_mode():
                output = self.model.generate(
                    **encoded,
                    max_new_tokens=64,
                    do_sample=False,
                    pad_token_id=self.tokenizer.pad_token_id,
                )
            continuation = output[0, encoded["input_ids"].shape[1] :]
            results.append(self.tokenizer.decode(continuation, skip_special_tokens=True))
        return results


mlflow.models.set_model(LocalLanguageModel())
