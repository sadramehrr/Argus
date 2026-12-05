export type Bounds = { x: number; y: number; width: number; height: number };

export function treemap<T>(items: readonly T[], weight: (item: T) => number, bounds: Bounds = { x: 0, y: 0, width: 100, height: 100 }): { item: T; bounds: Bounds }[] {
  if (!items.length) return [];
  if (items.length === 1) return [{ item: items[0], bounds }];
  const total = items.reduce((sum, item) => sum + weight(item), 0);
  let split = 1;
  let first = weight(items[0]);
  while (split < items.length - 1) {
    const next = first + weight(items[split]);
    if (Math.abs(next - total / 2) >= Math.abs(first - total / 2)) break;
    first = next;
    split++;
  }
  const { x, y, width, height } = bounds;
  const share = first / total;
  const horizontal = width * 1.5 >= height;
  const left = horizontal ? { ...bounds, width: width * share } : { ...bounds, height: height * share };
  const right = horizontal ? { x: x + left.width, y, width: width - left.width, height }
    : { x, y: y + left.height, width, height: height - left.height };
  return [...treemap(items.slice(0, split), weight, left), ...treemap(items.slice(split), weight, right)];
}
