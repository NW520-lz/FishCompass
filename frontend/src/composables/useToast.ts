import { ref } from 'vue';

export interface ToastItem {
  id: number;
  kind: 'info' | 'success' | 'error';
  message: string;
}

const toasts = ref<ToastItem[]>([]);
let nextId = 1;

export function useToast() {
  function push(message: string, kind: 'info' | 'success' | 'error' = 'info') {
    const id = nextId++;
    toasts.value.push({ id, kind, message });
    window.setTimeout(() => {
      toasts.value = toasts.value.filter((t) => t.id !== id);
    }, 4200);
  }

  function dismiss(id: number) {
    toasts.value = toasts.value.filter((t) => t.id !== id);
  }

  return { toasts, push, dismiss };
}
