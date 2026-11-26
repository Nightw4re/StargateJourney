package net.povstalec.sgjourney.common.sgjourney;

/** Inventory meter shared by the memory crystal and a computer holding that crystal. */
public final class MemoryDisplayRules
{
	public static boolean visible(int size)
	{
		return size > 0;
	}

	public static int width(int size, int capacity)
	{
		return (int) Math.floor(13.0F * (float) size / capacity);
	}
}

